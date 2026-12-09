<?php

namespace Tests\Feature;

use App\Custom\ProjectSites;
use Tests\TestCase;

/**
 * Databook Ops and About are separate (owner, 2026-10-30; docs/ONE-MENU-PLAN.md §4): Ops is a
 * project at /sites/ops like every other, About is Databook's own pages. Ops ran About, at
 * /about/…, from 2026-10-29 to 10-30, and those addresses 301 to the same page under
 * /sites/ops. With the api unreachable (CI's empty stack), About is its own page and the Ops
 * site's public evals answer as before.
 */
class OpsAboutTest extends TestCase
{
    protected function setUp(): void
    {
        parent::setUp();
        config(['apis.fapi_entry' => 'http://127.0.0.1:9', 'cache.default' => 'array',   // refuses every connection
            'services.payload.url' => 'http://127.0.0.1:9']);                           // and the CMS (About's Blog)
        // The api refuses every call here; the site's restricted-route list is known (empty),
        // or SiteArtifact fails closed with a 503 (review 2026-11-14 L3).
        \Illuminate\Support\Facades\Cache::put('site_restricted:ops', [], 3600);
    }

    public function test_every_project_ops_included_lives_under_sites(): void
    {
        $this->assertSame('/sites/ops', ProjectSites::url('ops'));
        $this->assertSame('/sites/ops/questions?waiting=1', ProjectSites::url('ops', 'questions?waiting=1'));
        $this->assertSame('/sites/civil-service-reform', ProjectSites::url('civil-service-reform'));
        $this->assertSame(url('/sites/ops'), route('project-site', ['project' => 'ops']));
        $this->assertSame(url('/sites/ops/about'), route('project-site.about', ['project' => 'ops']));
        $this->assertSame(url('/sites/ops/adding-a-section'), route('project-site.document', ['project' => 'ops', 'doc' => 'adding-a-section']));
        $this->assertSame(url('/sites/databook-ai/evals'), route('maintenance.evals'));   // Improve Databook AI's since 2026-11-25
        $this->assertSame(url('/sites/ops'), route('maintenance.home'));
        $this->assertSame(url('/about'), route('about'));
    }

    public function test_with_no_ops_site_about_is_its_own_page_and_the_evals_answer(): void
    {
        // The rows scripts/frontend-smoke-baseline.tsv records for these addresses (CI's stack).
        $this->get('/about')->assertOk()->assertViewIs('about.project');
        foreach (['/sites/ops/mcp-tools', '/sites/ops/chat-sections'] as $path)
            $this->get($path)->assertOk();
        // the evals' pages are Improve Databook AI's since 2026-11-25 (AiSiteMoveTest has their rows)
        \Illuminate\Support\Facades\Cache::put('site_restricted:databook-ai', [], 3600);
        $this->get('/sites/databook-ai/ask-feedback')->assertOk()->assertSee('could not be read just now');
        // The site's own Home: the api is down here, which is "briefly unavailable", never
        // "not found" (review 2026-11-14 M4; ProjectSiteTest has the 404 for an answer of none).
        $this->get('/sites/ops')->assertStatus(503);
        // About's own pages keep their answers (privacy and terms 404 until published).
        $this->get('/about/data')->assertStatus(301);
        $this->get('/about/privacy')->assertNotFound();
    }

    public function test_the_ask_feedback_summary_shows_counts_and_accepted_themes_only(): void
    {
        // docs/ASK-FEEDBACK-PLAN.md F5: every figure the api's, the count beside the share.
        \Illuminate\Support\Facades\Cache::put('public_ask_feedback:summary', ['weeks_shown' => 12,
            'total' => ['ratings' => 7, 'up' => 5, 'share_up' => 0.714],
            'weeks' => [['week' => '2026-11-16', 'ratings' => 3, 'up' => 2, 'share_up' => 0.667],
                        ['week' => '2026-11-23', 'ratings' => 4, 'up' => 3, 'share_up' => 0.75]],
            'reasons' => [['reason' => 'too_slow', 'label' => 'Too slow', 'n' => 2]],
            'themes' => [['title' => 'Totals <b>look</b> wrong', 'tasks' => [3], 'accepted' => '2026-11-24']]], 300);
        \Illuminate\Support\Facades\Cache::put('site_restricted:databook-ai', [], 3600);
        $html = $this->get('/sites/databook-ai/ask-feedback')->assertOk()->getContent();
        $this->assertStringContainsString('71% of 7', $html);
        $this->assertStringContainsString('3 (75%)', $html);
        $this->assertStringContainsString('Too slow: 2', $html);
        $this->assertStringContainsString('Totals &lt;b&gt;look&lt;/b&gt; wrong', $html, 'a title is text');
        // an accepted theme's tasks are Improve Databook AI's site's since 2026-11-25
        $this->assertStringContainsString('href="' . route('project-site.task', ['project' => 'databook-ai', 'number' => 3]) . '"', $html);
        $this->assertLessThan(strpos($html, '2026-11-16'), strpos($html, '2026-11-23'), 'newest week first');
    }

    public function test_the_styleguide_is_the_ops_sites(): void
    {
        // Owner, 2026-11-09: the Styleguide moved from About to the Ops site; the old addresses 301.
        $this->get('/sites/ops/styleguide')->assertOk()->assertViewIs('styleguide');
        $this->get('/sites/ops/styleguide/components')->assertOk()->assertViewIs('components-demo');
        $this->get('/sites/ops/styleguide/provenance')->assertOk()->assertViewIs('styleguide-provenance');
        $this->get('/styleguide')->assertStatus(301)->assertRedirect('/sites/ops/styleguide');
        $this->get('/styleguide/components')->assertStatus(301)->assertRedirect('/sites/ops/styleguide/components');
        $this->get('/styleguide/provenance')->assertStatus(301)->assertRedirect('/sites/ops/styleguide/provenance');
        // About no longer offers it, and its Blog leads with the newest posts (none here: the CMS
        // is unreachable, so the heading alone, linking the Blog).
        $about = $this->get('/about')->assertOk()->getContent();
        $this->assertStringNotContainsString('Styleguide', $about);
        $this->assertNotFalse(strpos($about, ' Blog</h2>'), 'the Blog band has its section head');
        $this->assertLessThan(strpos($about, ' Explore</h2>'), strpos($about, ' Blog</h2>'), 'the Blog sits above Explore');
        $this->assertStringContainsString('href="' . route('blog') . '"', $about);
    }

    public function test_the_addresses_ops_had_under_about_move_to_sites_ops(): void
    {
        // the evals' pages went on to Improve Databook AI (2026-11-25): one hop
        $this->get('/about/evals?run=3')->assertStatus(301)->assertRedirect('/sites/databook-ai/evals?run=3');
        $this->get('/about/test-questions/A01')->assertStatus(301)->assertRedirect('/sites/databook-ai/test-questions/A01');
        $this->get('/about/questions')->assertStatus(301)->assertRedirect('/sites/ops/questions');
        $this->get('/about/decisions/2026-10-12-router-off')->assertStatus(301)->assertRedirect('/sites/ops/decisions/2026-10-12-router-off');
        // its About tool, The Project, was /about/project; /about/about was its alias
        $this->get('/about/project')->assertStatus(301)->assertRedirect('/sites/ops/about');
        $this->get('/about/about')->assertStatus(301)->assertRedirect('/sites/ops/about');
        // its older name too
        $this->get('/sites/databook-maintenance')->assertStatus(301)->assertRedirect('/sites/ops');
        $this->get('/sites/databook-maintenance/evals?run=3')->assertStatus(301)->assertRedirect('/sites/databook-ai/evals?run=3');
        // About's own pages are never taken by the move
        $this->get('/about/methods')->assertOk();
    }

    public function test_a_one_click_unsubscribe_sent_to_the_old_address_still_reaches_its_check(): void
    {
        // a POST cannot follow a 301: answered in place, refused here only by the signature check
        // (never 405 for the method or 419 for CSRF)
        $this->post('/about/reminders/stop?email=a%40example.org&sig=bad')->assertForbidden();
    }
}
