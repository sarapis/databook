<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * AI helpers (docs/AI-HELPERS-PLAN.md), the job finder first: <x-db.ai-helper> and
 * App\Http\Controllers\Helpers. The api holds every check (routers/helpers.py, test_helpers.py);
 * here: the box offers the AI only to a viewer who may run it (signed out: HELPERS_PUBLIC and a
 * Turnstile key), the plain search always; the proxies forward what the api needs and keep the
 * device id in its cookie; a refusal passes through; the switch off is a 404.
 */
class HelpersTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

    protected function setUp(): void
    {
        parent::setUp();
        config(['cache.default' => 'array', 'ask.helpers' => true, 'ask.helpers_public' => true,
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

    public function test_signed_out_with_public_on_the_box_offers_the_ai_behind_turnstile(): void
    {
        $html = (string) $this->blade('<x-db.ai-helper key="job-finder" />');
        $this->assertStringContainsString('data-ai="1"', $html);
        $this->assertStringContainsString('data-turnstile="0x4AAAAtest"', $html);
        $this->assertStringContainsString('data-mode="ai"', $html);
        $this->assertStringContainsString('Search by these words', $html);
        $this->assertStringContainsString('data-ticket-url="' . route('helpers.ticket', ['key' => 'job-finder']) . '"', $html);
        $this->assertStringContainsString('never decides whether you qualify', $html);
        $this->assertStringContainsString('js/ai-helper.js', $html);
    }

    public function test_with_either_switch_off_the_box_still_searches_but_offers_no_ai(): void
    {
        foreach ([['ask.helpers' => false], ['ask.helpers_public' => false], ['services.turnstile.site_key' => '']] as $off) {
            config(['ask.helpers' => true, 'ask.helpers_public' => true, 'services.turnstile.site_key' => '0x4AAAAtest']);
            config($off);
            $html = (string) $this->blade('<x-db.ai-helper key="job-finder" />');
            $this->assertStringContainsString('data-ai="0"', $html, json_encode($off));
            $this->assertStringNotContainsString('data-mode="ai"', $html);
            $this->assertStringContainsString('data-mode="search"', $html);
            $this->assertStringContainsString('data-turnstile=""', $html);
        }
    }

    public function test_the_plain_search_posts_the_words_and_pay_in_a_body_never_a_url(): void
    {
        $this->api(['/get/titles/by-work' => ['available' => true, 'words' => ['accounting'],
            'cards' => [['code' => '40510', 'title' => 'Accountant']]]]);
        $r = $this->postJson('/titles/by-work', ['q' => 'accounting', 'min_pay' => '$80,000'])->assertOk()
            ->assertJson(['cards' => [['code' => '40510']], 'words' => ['accounting']]);
        $this->assertSame('no-store, private', $r->headers->get('Cache-Control'));
        $call = $this->calls()[0];
        $this->assertSame('POST', $call['method']);
        $this->assertSame('/get/titles/by-work', $call['uri'], 'what a reader typed never sits in a URL');
        $this->assertSame(['q' => 'accounting', 'limit' => 8, 'min_pay' => 80000], $call['body']);
        $this->get('/titles/by-work?q=accounting')->assertStatus(405);
    }

    public function test_the_plain_search_says_so_when_the_api_fails_and_is_not_cached(): void
    {
        $this->api(['/get/titles/by-work' => ['__status' => 503, '__body' => ['detail' => 'down']]]);
        $r = $this->postJson('/titles/by-work', ['q' => 'nurse'])->assertStatus(503);
        $this->assertSame('no-store, private', $r->headers->get('Cache-Control'));
    }

    public function test_the_ticket_proxy_sends_device_ip_inputs_refinement_and_token(): void
    {
        $this->api(['/helpers/job-finder/ticket' => ['ticket' => str_repeat('t', 43), 'runs_left' => 4]]);
        $r = $this->postJson('/helpers/job-finder/ticket', ['turnstile' => 'tok', 'min_pay' => '$60,000',
                'education' => 'bachelor', 'exam_ok' => '0', 'refine_of' => 12])
            ->assertOk()->assertJson(['ticket' => str_repeat('t', 43), 'runs_left' => 4])->assertCookie('db_ask_device');
        $this->assertSame('no-store, private', $r->headers->get('Cache-Control'));
        $body = $this->calls()[0]['body'];
        $this->assertSame('tok', $body['turnstile']);
        $this->assertSame(['min_pay' => 60000, 'education' => 'bachelor', 'exam_ok' => false], $body['inputs']);
        $this->assertSame(12, $body['refine_of']);
        $this->assertMatchesRegularExpression('/^[A-Za-z0-9_-]{32}$/', $body['device']);
        $this->assertNotEmpty($body['ip']);
        $this->assertArrayNotHasKey('request', $body, 'the request text goes to the chat service, never through here');
        $device = $body['device'];
        $this->withCredentials()->withCookie('db_ask_device', $device)->postJson('/helpers/job-finder/ticket', [])->assertOk();
        $second = $this->calls()[1]['body'];
        $this->assertSame($device, $second['device']);
        $this->assertArrayNotHasKey('inputs', $second);
        $this->assertArrayNotHasKey('turnstile', $second);
    }

    public function test_the_apis_refusal_passes_through_and_the_switch_or_an_unknown_helper_is_a_404(): void
    {
        $this->api(['/helpers/job-finder/ticket' => ['__status' => 429, '__body' => ['code' => 'quota_exhausted', 'detail' => 'This device has run its 5 searches today.']]]);
        $this->postJson('/helpers/job-finder/ticket', [])->assertStatus(429)
            ->assertJson(['code' => 'quota_exhausted', 'detail' => 'This device has run its 5 searches today.']);
        $this->postJson('/helpers/resume-writer/ticket', [])->assertStatus(404);
        config(['ask.helpers' => false]);
        $this->postJson('/helpers/job-finder/ticket', [])->assertStatus(404);
        $this->postJson('/helpers/job-finder/rate', ['run_id' => 3, 'rating' => 'up'])->assertStatus(404);
    }

    public function test_a_rating_names_the_run_and_card_and_a_signed_out_one_its_device(): void
    {
        $this->api(['/ask/feedback' => ['__status' => 201, '__body' => ['id' => 1]]]);
        $this->postJson('/helpers/job-finder/rate', ['run_id' => 3, 'rating' => 'down', 'target' => '40510',
                'reasons' => ['missing_data', 'made-up'], 'comment' => ' none fit '])->assertOk()->assertJson(['ok' => true]);
        $body = $this->calls()[0]['body'];
        $this->assertSame('helper', $body['kind']);
        $this->assertSame(3, $body['helper_run_id']);
        $this->assertSame('40510', $body['target_key']);
        $this->assertSame(['missing_data'], $body['reasons']);
        $this->assertSame('none fit', $body['comment']);
        $this->assertArrayHasKey('device', $body);
        $this->postJson('/helpers/job-finder/rate', ['run_id' => 'x', 'rating' => 'up'])->assertStatus(422);
        $this->postJson('/helpers/job-finder/rate', ['run_id' => 3, 'rating' => 'meh'])->assertStatus(422);
    }
}
