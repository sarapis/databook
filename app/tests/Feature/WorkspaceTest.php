<?php

namespace Tests\Feature;

use App\Http\Middleware\VerifyCsrfToken;
use Tests\TestCase;

/**
 * The logged-in workspace (/review/*, /admin/*) rendered and exercised through
 * the real kernel — what api/tests' source scans cannot see: a page that
 * actually renders, a middleware that actually refuses, and the payload a proxy
 * actually sends.
 *
 * Identity is off in this suite (the config default), so the workspace gate refuses
 * every request (review 2026-11-14 L30); the signed-in paths live in ReviewGateTest.
 */
class WorkspaceTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private string $log = '';

    protected function tearDown(): void
    {
        if ($this->server) {
            proc_terminate($this->server);
            proc_close($this->server);
        }
        if ($this->log && file_exists($this->log))
            unlink($this->log);
        parent::tearDown();
    }

    /** Start the recording stub API and point the app at it. */
    private function recordingApi(): void
    {
        $this->log = tempnam(sys_get_temp_dir(), 'apirec');
        $port = null;
        $port = $this->startStubApi(['API_RECORDER_LOG' => $this->log]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function recorded(): array
    {
        $lines = array_filter(explode("\n", (string)file_get_contents($this->log)));
        return array_map(fn ($l) => json_decode($l, true), array_values($lines));
    }

    /** An API that refuses every connection (port 9, "discard", closed). */
    private function unreachableApi(): void
    {
        config(['apis.fapi_entry' => 'http://127.0.0.1:9']);
    }

    public function test_a_workspace_post_without_a_csrf_token_is_refused(): void
    {
        $this->recordingApi();
        // ⚠ Laravel's VerifyCsrfToken lets EVERY request through while
        // runningUnitTests() — i.e. while env is 'testing' — so a CSRF test that
        // leaves the env alone passes against an app with no CSRF at all. Leave
        // the testing env for this request.
        $this->app['env'] = 'local';
        $this->post('/review/program-names/some-item', ['verb' => 'accept'])
            ->assertStatus(419);
        $this->patch('/sites/ops/org-register/1', ['type' => 'Division'])->assertStatus(419);
        $this->assertSame([], $this->recorded(), 'a refused request still reached the API');
    }

    public function test_a_basic_credential_is_no_gate_identity(): void
    {
        // review 2026-11-14 L30 (owner ruling): identity off (this suite's default), the
        // workspace refuses even a request carrying a Basic credential, which PHP turns into
        // PHP_AUTH_USER unverified. These used to assert the name was forwarded as the actor.
        $this->recordingApi();
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->withServerVariables(['PHP_AUTH_USER' => 'alice'])
            ->patchJson('/sites/ops/org-register/170100340', ['type' => 'Division'])->assertStatus(403);
        $this->withServerVariables(['PHP_AUTH_USER' => 'reviewer-two'])
            ->post('/review/program-names/item-1', ['verb' => 'accept'])->assertStatus(403);
        $this->assertSame([], $this->recorded(), 'a Basic credential reached the API');
    }

    public function test_with_no_gate_identity_the_request_never_reaches_the_api(): void
    {
        // ⚠ This used to assert 200 with the page's `actor` dropped (the local-dev
        // case). The workspace gate (RequireWorkspaceRole) now refuses outright
        // when there is no verified credential, so the property is stronger: the
        // page-supplied actor cannot reach the API because nothing does.
        $this->recordingApi();
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->postJson('/sites/ops/org-register/170100340/unretire', ['actor' => 'mallory'])
            ->assertStatus(403);
        $this->assertSame([], $this->recorded(), 'an unauthenticated request reached the API');
    }
}
