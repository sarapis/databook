<?php

namespace Tests\Feature;

use App\Http\Controllers\FinancesController;
use Illuminate\Http\Request;
use Tests\TestCase;

/**
 * The budget explorer's comparison set lives in the URL fragment, never the query (performance
 * #1483): a residential-proxy crawler walked `?vs=` sets with forged same-site Referers, 288,389
 * distinct URLs on 2026-11-29. An old `?vs=` link redirects to the same page with the set after `#`.
 */
class BudgetCompareFragmentTest extends TestCase
{
    private function go(string $qs): ?\Illuminate\Http\RedirectResponse
    {
        return FinancesController::vsToFragment(Request::create('http://localhost/x?' . $qs), 'https://databook.nyc/finances/budget/agency/170010040');
    }

    public function test_a_vs_query_moves_to_the_fragment_and_keeps_every_other_choice(): void
    {
        $r = $this->go('fiscal_year=2021&vs=170010801%2C170010901%2C170010850&tab=plans');
        $this->assertSame(302, $r->getStatusCode());
        $this->assertSame('https://databook.nyc/finances/budget/agency/170010040?fiscal_year=2021&tab=plans#vs=170010801,170010901,170010850',
            $r->headers->get('Location'));
        $this->assertStringContainsString('no-store', $r->headers->get('Cache-Control'), 'the edge must never replay a redirect');
    }

    public function test_only_digits_reach_the_fragment_and_an_empty_set_leaves_none(): void
    {
        $this->assertSame('https://databook.nyc/finances/budget/agency/170010040#vs=1,2',
            $this->go('vs=1,%3Cscript%3E,2,x')->headers->get('Location'));
        $this->assertSame('https://databook.nyc/finances/budget/agency/170010040?fiscal_year=2024',
            $this->go('fiscal_year=2024&vs=')->headers->get('Location'));
    }

    public function test_a_page_without_vs_is_not_redirected(): void
    {
        $this->assertNull($this->go('fiscal_year=2024&tab=funding'));
        $this->assertNull($this->go(''));
    }
}
