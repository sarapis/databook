<?php

namespace Tests\Feature;

use Tests\TestCase;

/**
 * The public evals' pages moved from the Databook Ops site to Improve Databook AI's (owner,
 * 2026-11-25; docs/WORKSPACE-REGROUP-PLAN.md Q1). Pins what CI's empty stack observes
 * (scripts/frontend-smoke-baseline.tsv): the pages answer at their new addresses with the api
 * unreachable, as they did on Ops, and every old address 301s there, query string kept.
 */
class AiSiteMoveTest extends TestCase
{
    public function test_the_evals_pages_answer_on_the_ai_site_and_their_old_addresses_move(): void
    {
        config(['apis.fapi_entry' => 'http://127.0.0.1:9', 'cache.default' => 'array']);   // the api refuses every connection
        // CI's empty stack ANSWERS that the site has no restricted pages; refused, SiteArtifact fails
        // closed with a 503 (review 2026-11-14 L3), so the answer is given here as OpsAboutTest does.
        \Illuminate\Support\Facades\Cache::put('site_restricted:databook-ai', [], 3600);
        foreach (['evals', 'ask-feedback', 'test-questions'] as $page)
            $this->assertSame(200, $this->get("/sites/databook-ai/$page")->status(), $page);
        $this->assertSame('/sites/databook-ai/evals', parse_url(route('maintenance.evals'), PHP_URL_PATH), 'the route names follow');
        $moves = ['/sites/ops/evals' => '/sites/databook-ai/evals',
                  '/sites/ops/ask-feedback' => '/sites/databook-ai/ask-feedback',
                  '/sites/ops/test-questions' => '/sites/databook-ai/test-questions',
                  '/sites/ops/test-questions/Q03' => '/sites/databook-ai/test-questions/Q03',
                  '/sites/ops/evals?run=7' => '/sites/databook-ai/evals?run=7',
                  // the oldest address goes straight there, one hop
                  '/sites/databook-maintenance/evals' => '/sites/databook-ai/evals',
                  '/sites/databook-maintenance/test-questions/Q03' => '/sites/databook-ai/test-questions/Q03',
                  // ...and the rest of it still goes to Ops
                  '/sites/databook-maintenance/mcp-tools' => '/sites/ops/mcp-tools'];
        foreach ($moves as $from => $to)
            $this->get($from)->assertStatus(301)->assertRedirect($to);
    }
}
