<?php

namespace Tests\Feature;

use Tests\TestCase;

/**
 * The notices sections' publication-year control (noticessection.blade.php). The table
 * loads one year at a time, so there is no "all years": its placeholder used to be a
 * choosable empty value, and picking it again loaded year '' and left the table at
 * "Showing 0 to 0 of 0 entries" (live on /notices/all, 2026-10-23). It also shared the id
 * `filter-1` with the Agency column's filter (DBTable.columnFilters), whose label then
 * pointed at it.
 */
class NoticesPageTest extends TestCase
{
    public function test_the_year_control_cannot_load_an_empty_year_and_has_its_own_id(): void
    {
        config(['apis.fapi_entry' => 'http://127.0.0.1:1', 'cache.default' => 'array']);   // the api down
        foreach (['all', 'public-hearings', 'contract-awards'] as $section) {
            $html = $this->get("/notices/$section")->assertOk()->getContent();
            $this->assertStringContainsString('id="pub-date-filter"', $html, $section);
            $this->assertStringContainsString('<option value="" disabled>- Publication Date -</option>', $html, $section);
            $this->assertMatchesRegularExpression("/\\.on\\('change', function \\(\\) \\{\\s*if \\(!\\\$\\(this\\)\\.val\\(\\)\\) return;\\s*year = /", $html, $section);
            // filter-N is the column filters' (made in the browser), never written into the page
            $this->assertStringNotContainsString('id="filter-1"', $html, $section);
        }
    }
}
