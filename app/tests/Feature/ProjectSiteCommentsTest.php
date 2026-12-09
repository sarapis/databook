<?php

namespace Tests\Feature;

use App\Http\Middleware\VerifyCsrfToken;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Route;
use Tests\TestCase;

/**
 * Answers and comments on project sites (phase 2; ProjectSite::comment, the
 * project-site._comments partial, SiteModeration). The api checks the target, the
 * person, a suspension and the daily limit itself (api/tests/test_site_comments.py);
 * these pin what the APP offers, sends and renders. The live payload is the real
 * one (tests/stubs/project-site-live.json) plus the `comments` the api adds.
 */
class ProjectSiteCommentsTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';
    private const SITE = '/sites/digital-services';

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

    protected function setUp(): void
    {
        parent::setUp();
        config([
            'identity.enabled' => true,
            'identity.issuer' => self::ISS,
            'apis.fapi_entry' => 'http://127.0.0.1:1',
            'cache.default' => 'array',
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

    private function api(array $routes): void
    {
        $env = ['API_RECORDER_LOG' => $this->tmp('apirec'), 'API_RECORDER_ROUTES' => $this->tmp('apiroutes', json_encode($routes))];
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
        $this->log = $env['API_RECORDER_LOG'];
    }

    private function recorded(): array
    {
        $lines = array_filter(explode("\n", (string) file_get_contents($this->log)));
        return array_map(fn ($l) => json_decode($l, true), array_values($lines));
    }

    private function as(string $name, array $roles = []): self
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        foreach ($roles as $r)
            $db->table('grants')->insert(['person_id' => $id, 'role' => $r, 'granted_at' => now()]);
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-of-$name",
            'access_expires_at' => time() + 3600]]);
    }

    private function live(array $comments = []): array
    {
        $live = json_decode(file_get_contents(base_path('tests/stubs/project-site-live.json')), true);
        return $live + ['comments' => $comments + ['questions' => [], 'documents' => []]];
    }

    // ── what is shown ───────────────────────────────────────────────────────

    public function test_answers_render_escaped_with_their_credit_and_say_they_are_not_reviewed(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live(['questions' => ['evidence-of-need' => [
            ['id' => 3, 'body' => "<script>alert(1)</script>\nA renewal notice.", 'credit' => 'Val Volunteer', 'date' => '2026-10-11'],
        ]]])]);
        $this->get(self::SITE . '/questions')->assertOk()
            ->assertSee('&lt;script&gt;alert(1)&lt;/script&gt;', false)
            ->assertDontSee('<script>alert(1)</script>', false)
            ->assertSee('From Val Volunteer, October 11, 2026. Not reviewed.', false);
    }

    public function test_signed_out_a_reader_is_offered_sign_in_never_a_form(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live()]);
        $this->get(self::SITE . '/questions')->assertOk()
            ->assertSee('Sign in</a> to answer this question', false)
            ->assertDontSee('name="target_kind"', false);
        $this->get(self::SITE . '/overview')->assertOk()
            ->assertSee('id="comments"', false)
            ->assertSee('Sign in</a> to comment', false);
    }

    public function test_any_signed_in_person_gets_the_forms_with_no_grant(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live(['documents' => ['overview' => [
            ['id' => 4, 'body' => 'Useful overview.', 'credit' => 'a Databook User', 'date' => '2026-10-11'],
        ]]])]);
        $this->as('Commenter')->get(self::SITE . '/questions')->assertOk()
            ->assertSee('name="target_id" value="evidence-of-need"', false)
            ->assertSee('Post answer');
        $this->as('Commenter')->get(self::SITE . '/overview')->assertOk()
            ->assertSee('Useful overview.')
            ->assertSee('name="target_kind" value="document"', false)
            ->assertSee('Post comment');
    }

    // ── what is sent ────────────────────────────────────────────────────────

    public function test_an_answer_goes_to_the_api_as_the_person_and_returns_to_the_question(): void
    {
        $this->api(['/project-sites/digital-services/comments' => ['ok' => true, 'comment' => ['id' => 9]]]);
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->as('Commenter')->post(self::SITE . '/comments', [
            'target_kind' => 'question', 'target_id' => 'evidence-of-need', 'body' => 'A renewal notice.',
            'return' => self::SITE . '/questions#q5',
        ])->assertRedirect(self::SITE . '/questions#q5')
          ->assertSessionHas('site_comment_ok')
          ->assertSessionHas('site_comment_target', 'question:evidence-of-need');
        $call = $this->recorded()[0];
        $this->assertSame('POST', $call['method']);
        $this->assertSame('/project-sites/digital-services/comments', $call['uri']);
        $this->assertSame('token-of-Commenter', $call['user']);
        $this->assertSame(['target_kind' => 'question', 'target_id' => 'evidence-of-need', 'body' => 'A renewal notice.'], $call['body']);
    }

    public function test_a_refusal_shows_the_apis_reason_and_keeps_the_text(): void
    {
        $this->api(['/project-sites/digital-services/comments' => ['__status' => 403,
            '__body' => ['detail' => 'a reviewer has suspended your commenting on this project']]]);
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->as('Commenter')->post(self::SITE . '/comments', [
            'target_kind' => 'document', 'target_id' => 'overview', 'body' => 'Kept text', 'return' => self::SITE . '/overview#comments',
        ])->assertRedirect(self::SITE . '/overview#comments')
          ->assertSessionHas('site_comment_error', 'a reviewer has suspended your commenting on this project')
          ->assertSessionHasInput('body', 'Kept text');
    }

    public function test_the_return_path_never_leaves_the_project(): void
    {
        $this->api(['/project-sites/digital-services/comments' => ['ok' => true]]);
        $this->withoutMiddleware(VerifyCsrfToken::class);
        foreach (['https://evil.example/', '//evil.example/x', '/sites/other-project/questions', '/sites/digital-services-x', '/admin'] as $bad)
            $this->as('Commenter')->post(self::SITE . '/comments', [
                'target_kind' => 'question', 'target_id' => 'evidence-of-need', 'body' => 'x', 'return' => $bad,
            ])->assertRedirect(self::SITE);
    }

    public function test_a_signed_out_post_never_reaches_the_api(): void
    {
        $this->api(['/project-sites/digital-services/comments' => ['ok' => true]]);
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $r = $this->post(self::SITE . '/comments', ['target_kind' => 'question', 'target_id' => 'evidence-of-need', 'body' => 'x']);
        $this->assertNotSame(200, $r->getStatusCode());
        $this->assertSame([], $this->recorded());
    }

    // ── decision 22: an artifact's citing questions and its comments ─────────

    private function withArtifacts(array $comments = []): array
    {
        $live = $this->live($comments + ['artifacts' => []]);
        $live['manifest']['project']['home'] = 'research.digital-reform';
        $live['manifest']['project']['artifacts'] = [
            ['slug' => 'contracts', 'title' => 'Contracts', 'route' => 'research.digital-reform.contracts'],
            ['slug' => 'products', 'title' => 'Products', 'route' => 'research.digital-reform.products'],
        ];
        $contracts = ['kind' => 'external', 'name' => 'contracts-page', 'label' => 'the Contracts page',
                      'url' => 'https://databook.nyc/sites/digital-services/contracts'];
        foreach ($live['manifest']['questions'] as &$q)
            if (in_array($q['slug'], ['evidence-of-need', 'reviewer-names'], true))
                $q['see'] = [$contracts];
        return $live;
    }

    public function test_an_artifact_lists_the_public_questions_citing_it_and_takes_comments(): void
    {
        $this->api(['/project-sites/digital-services' => $this->withArtifacts(['artifacts' => ['contracts' => [
            ['id' => 5, 'body' => '<b>The queue</b> is useful.', 'credit' => 'Val Volunteer', 'date' => '2026-10-12'],
        ]]])]);
        $html = $this->as('Commenter')->get(self::SITE . '/contracts')->assertOk()->getContent();
        $box = substr($html, strpos($html, '<aside class="ps-citing"'));
        $box = substr($box, 0, strpos($box, '</aside>'));
        $this->assertStringContainsString('An open question about this page', $box);
        $this->assertStringContainsString('/sites/digital-services/questions#q5">Q5</a>', $box);
        $this->assertStringNotContainsString('#q6', $box, 'a members-only question is never listed');
        $this->assertStringContainsString('<h2 class="h5">Comments on this page</h2>', $html);
        $this->assertStringContainsString('&lt;b&gt;The queue&lt;/b&gt; is useful.', $html);
        $this->assertStringContainsString('name="target_kind" value="artifact"', $html);
        $this->assertStringContainsString('name="target_id" value="contracts"', $html);
        $this->assertStringContainsString('name="return" value="/sites/digital-services/contracts#comments"', $html);
    }

    public function test_home_takes_comments_and_a_page_below_an_artifact_does_not(): void
    {
        $this->api(['/project-sites/digital-services' => $this->withArtifacts()]);
        $home = $this->as('Commenter')->get(self::SITE)->assertOk()->getContent();
        $this->assertStringContainsString('name="target_id" value="home"', $home);
        $this->assertStringContainsString('name="return" value="/sites/digital-services#comments"', $home);
        $this->assertStringNotContainsString('class="ps-citing"', $home, 'no question cites Home');
        $below = $this->get(self::SITE . '/products/axon')->getContent();
        $this->assertStringNotContainsString('Comments on this page', $below);
    }

    public function test_an_artifact_comment_goes_to_the_api_and_shows_at_once(): void
    {
        $this->api(['/project-sites/digital-services/comments' => ['ok' => true, 'comment' => ['id' => 9]]]);
        Cache::put(\App\Http\Middleware\SiteArtifact::cacheKey('digital-services'), ['manifest' => ['docs' => []]], 60);
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->as('Commenter')->post(self::SITE . '/comments', [
            'target_kind' => 'artifact', 'target_id' => 'contracts', 'body' => 'Useful.',
            'return' => self::SITE . '/contracts#comments',
        ])->assertRedirect(self::SITE . '/contracts#comments')
          ->assertSessionHas('site_comment_target', 'artifact:contracts');
        $this->assertSame(['target_kind' => 'artifact', 'target_id' => 'contracts', 'body' => 'Useful.'], $this->recorded()[0]['body']);
        $this->assertNull(Cache::get(\App\Http\Middleware\SiteArtifact::cacheKey('digital-services')),
            'the frame (with its comments) is cached a minute: the post drops it, or the comment is not there');
    }

    // ── moderation pages ────────────────────────────────────────────────────

    public function test_the_suspensions_page_is_not_taken_for_a_queue_item(): void
    {
        $route = Route::getRoutes()->match(\Illuminate\Http\Request::create('/review/site-comments/people', 'GET'));
        $this->assertSame('review.site-people', $route->getName());
        $this->assertContains('workspace:reviewer', $route->gatherMiddleware());
    }

    public function test_a_reviewer_sees_who_is_suspended_and_lifts_it_through_the_api(): void
    {
        $this->api(['/project-sites/digital-services/suspensions' => ['project' => 'digital-services', 'suspensions' => [
            ['id' => 1, 'person_id' => 12, 'name' => 'Spammy', 'reason' => 'posted ads', 'suspended_by' => 'person:2',
             'suspended_at' => '2026-10-11T10:00:00+00:00', 'lifted_by' => null, 'lifted_at' => null]]],
            '/project-sites/digital-services/suspensions/lift' => ['lifted' => true]]);
        $this->as('Rev', ['reviewer'])->get('/review/site-comments/people?project=digital-services&person=12')->assertOk()
            ->assertSee('Spammy')->assertSee('posted ads')->assertSee('value="12"', false);
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->as('Rev', ['reviewer'])->post('/review/site-comments/people/lift', ['project' => 'digital-services', 'person_id' => 12])
            ->assertRedirect(route('review.site-people', ['project' => 'digital-services']))
            ->assertSessionHas('recorded');
        $lift = collect($this->recorded())->firstWhere('uri', '/project-sites/digital-services/suspensions/lift');
        $this->assertSame(['person_id' => 12], $lift['body']);
        $this->assertSame('token-of-Rev', $lift['user']);
    }

    public function test_a_person_without_review_rights_cannot_open_the_suspensions_page(): void
    {
        $this->api(['/project-sites/' => ['suspensions' => []]]);
        $r = $this->as('Commenter')->get('/review/site-comments/people?project=digital-services');
        $this->assertNotSame(200, $r->getStatusCode());
    }
}
