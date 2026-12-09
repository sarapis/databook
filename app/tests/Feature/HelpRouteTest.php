<?php

namespace Tests\Feature;

use Tests\TestCase;

/**
 * Help is a group of documents on the Ops site, headed by `help` (docs/HELP-PLAN.md D1, owner
 * 2026-11-24). /help is its short address, About lists it, and the footer links it.
 */
class HelpRouteTest extends TestCase
{
    public function test_help_is_the_ops_sites_help_document(): void
    {
        $this->get('/help')->assertStatus(301)->assertRedirect('/sites/ops/help');
        $this->assertSame(url('/help'), route('help'));
    }

    public function test_about_lists_help(): void
    {
        $labels = array_column(\App\Custom\SiteNav::sections()['about']['items'], 0);
        $this->assertContains('Help', $labels);
    }

    public function test_the_footer_links_help(): void
    {
        $html = view('components.db.site-footer')->render();
        $this->assertStringContainsString('href="' . route('help') . '"', $html);
    }
}
