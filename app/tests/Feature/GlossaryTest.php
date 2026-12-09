<?php

namespace Tests\Feature;

use Tests\TestCase;

/** The site glossary (/glossary, 2026-10-18): every term, anchored, linked from the footer. */
class GlossaryTest extends TestCase
{
    public function test_the_glossary_lists_every_term_with_its_anchor_and_the_former_name(): void
    {
        $page = $this->get('/glossary')->assertOk();
        foreach (\App\Custom\Glossary::TERMS as $slug => $t) {
            $page->assertSee('id="' . $slug . '"', false)->assertSee($t['term']);
        }
        $page->assertSee('authorized limit (former name)')
             ->assertSee('an estimate of need, not a cap', false)
             ->assertSee('href="' . route('glossary') . '"', false);   // the footer link
    }

    public function test_the_markdown_for_ai_agents_is_every_term_once_in_the_glossarys_own_words(): void
    {
        // /glossary.md is what the open MCP's resource://databook/glossary reads: the class's
        // wording, rendered, never a copy (api/tests/test_mcp_leadership_sites.py).
        $res = $this->get('/glossary.md')->assertOk();
        $this->assertStringStartsWith('text/markdown', $res->headers->get('Content-Type'));
        $md = $res->getContent();
        preg_match_all('/^### (.+)$/m', $md, $m);
        $this->assertCount(count(\App\Custom\Glossary::TERMS), $m[1]);
        foreach (\App\Custom\Glossary::TERMS as $slug => $t) {
            $this->assertContains($t['term'], $m[1]);
            $this->assertStringContainsString(route('glossary') . '#' . $slug, $md);
            $this->assertStringContainsString($t['short'], $md);
            foreach ($t['body'] as $para)
                $this->assertStringContainsString($para, $md);
        }
    }

    public function test_with_the_api_down_the_site_terms_render_and_the_review_terms_say_so(): void
    {
        // One glossary (docs/ONE-MENU-PLAN.md step 3): the review terms come from the api; CI's
        // empty stack, like any outage, still gets every site term and a 200
        // (scripts/frontend-smoke-baseline.tsv's /glossary row). WorkspaceShellTest renders them.
        config(['apis.fapi_entry' => 'http://127.0.0.1:9', 'cache.default' => 'array']);
        $this->get('/glossary')->assertOk()
            ->assertSee('id="registered-amount"', false)
            ->assertSeeInOrder(['Reviewing in the Workspace', 'These terms are not available right now.']);
    }

    public function test_a_term_component_links_its_entry_and_an_unknown_slug_renders_plain(): void
    {
        $html = \Illuminate\Support\Facades\Blade::render('<x-db.term slug="registered-amount">registered amount</x-db.term> <x-db.term slug="nope">plain</x-db.term>');
        $this->assertStringContainsString('href="' . route('glossary') . '#registered-amount"', $html);
        $this->assertStringContainsString('class="db-term"', $html);
        $this->assertStringNotContainsString('#nope', $html);
        $this->assertStringContainsString('plain', $html);
    }
}
