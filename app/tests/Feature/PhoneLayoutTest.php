<?php

namespace Tests\Feature;

use Tests\TestCase;

/**
 * The classic site on a phone (docs/ONE-MENU-PLAN.md step 4, N10; 2026-10-29). Measured on
 * prod at 390x844 before: a 47px disclaimer on every page, a 542px home hero, and section
 * submenus whose current page sat off screen behind a hidden scrollbar. The CSS lives in
 * databook-components.css; this pins the markup and the script it needs.
 */
class PhoneLayoutTest extends TestCase
{
    public function test_the_disclaimer_says_both_facts_in_its_short_phone_form_too(): void
    {
        $html = $this->get('/glossary')->assertOk()->getContent();
        $this->assertStringContainsString('<span class="db-disclaimer-long">Databook is a nonprofit project of <a href="https://sarapis.org"', $html);
        $short = substr($html, strpos($html, '<span class="db-disclaimer-short">'), 200);
        $this->assertStringContainsString('Nonprofit <a href="https://sarapis.org"', $short);
        $this->assertStringContainsString('project, not NYC government', $short);
    }

    public function test_a_section_submenu_carries_the_script_that_scrolls_to_the_current_page(): void
    {
        $html = $this->get('/organizations/chart')->getContent();
        $at = strpos($html, '<div class="db-submenu">');
        $this->assertNotFalse($at, 'the Organizations submenu renders');
        $after = substr($html, $at, 6000);
        $this->assertStringContainsString("row.querySelector('.db-submenu-link.is-active')", $after);
        $this->assertStringContainsString("'is-scroll-right'", $after);
    }

    public function test_the_phone_rules_are_in_the_design_system(): void
    {
        $css = file_get_contents(public_path('css/databook-components.css'));
        foreach (['.db-disclaimer-short { display: none; }', '.db-submenu-inner.is-scroll-right', '.db-hero-copy h1 { font-size: var(--db-text-2xl); }'] as $rule)
            $this->assertStringContainsString($rule, $css);
    }

    public function test_the_jobs_dashboard_folds_only_the_scope_note_s_detail_and_only_with_its_script(): void
    {
        // The claim stays outside the fold; the named exclusions fold on a phone, and only
        // once the script has run (.js-fold), so with no script the whole note shows.
        $v = file_get_contents(resource_path('views/titles_overview.blade.php'));
        $at = strpos($v, 'id="jobsScope"');
        $note = substr($v, $at, 1500);
        $detail = substr($note, strpos($note, '<span class="db-scope-detail">'));
        $this->assertStringContainsString('Department of Education', substr($detail, 0, strpos($detail, '</span>')));
        $outside = substr($note, 0, strpos($note, '<span class="db-scope-detail">')) . substr($detail, strpos($detail, '</span>'));
        $this->assertStringContainsString('central careers portal', $outside);
        $this->assertStringContainsString('not a count of every City vacancy', $outside);
        $this->assertStringContainsString("n.classList.add('js-fold')", $v);
        $css = file_get_contents(public_path('css/databook-components.css'));
        $this->assertStringContainsString('.db-scope-fold.js-fold:not(.is-open) .db-scope-detail { display: none; }', $css);
    }

    public function test_a_filter_bar_s_controls_never_outgrow_the_screen(): void
    {
        // Contracts' Industry and Expense category ran past a 390px screen (2026-10-29).
        $css = file_get_contents(public_path('css/databook-components.css'));
        $this->assertStringContainsString('.db-filter-bar .db-field { min-width: 0; }', $css);
        $this->assertStringContainsString('.db-filter-bar .db-select, .db-filter-bar .db-input { max-width: 100%; }', $css);
    }
}
