<?php

namespace Tests\Feature;

use App\Custom\SiteNav;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Blade;
use Tests\TestCase;

/**
 * A Data page's tab says what its page head says (owner, 2026-10-30): the head's title, its
 * section, the site; a section's home names the section and the menu's description of it.
 */
class DataTabTitleTest extends TestCase
{
    private function at(string $path): void
    {
        $r = Request::create('http://localhost' . $path);
        $this->app->instance('request', $r);
        \Illuminate\Support\Facades\Request::clearResolvedInstance('request');
        app('url')->setRequest($r);
    }

    public function test_a_page_under_a_section_names_itself_then_the_section(): void
    {
        foreach (['/projects/budget-lines' => ['Budget Lines', 'Budget Lines · Capital Projects'],
                  '/notices/public-hearings' => ['Public Hearings', 'Public Hearings · Notices · News'],
                  '/procurement/transactions' => ['Transactions', 'Transactions · Procurement'],
                  '/districts/cc' => ['City Council', 'City Council · Districts'],
                  // a page named as its section says it once
                  '/jobs' => ['Jobs', 'Jobs']] as $path => [$head, $tab]) {
            $this->at($path);
            $this->assertSame($tab, SiteNav::dataTabTitle($head), $path);
        }
    }

    public function test_a_sections_home_names_the_section_and_its_menu_description(): void
    {
        foreach (['/news' => 'News: City newsrooms, hearings, board meetings and City Record notices',
                  '/jobs-dashboard' => 'Jobs: Open jobs and civil service titles',
                  '/schools' => 'Schools: Public schools',
                  // a description that only repeats the name is dropped
                  '/projects/about' => 'Capital Projects'] as $path => $tab) {
            $this->at($path);
            $this->assertSame($tab, SiteNav::dataTabTitle('whatever the head says'), $path);
        }
    }

    public function test_off_data_there_is_no_data_tab_title(): void
    {
        $this->at('/about');
        $this->assertNull(SiteNav::dataTabTitle('About'));
    }

    public function test_the_page_head_names_the_tab_and_the_head_prints_it_over_the_controllers_title(): void
    {
        $this->at('/finances/revenue');
        Blade::render('<x-db.page-head title="Revenue" />');
        // a second head on the page does not rename the tab
        Blade::render('<x-db.page-head title="Something else" />');
        $head = view('sub.head', ['pagetitle' => 'Revenue - Finances | Databook'])->render();
        $this->assertStringContainsString('<title>Revenue · Finances · Databook NYC</title>', $head);
    }

    public function test_a_head_given_its_own_trail_leaves_the_tab_alone(): void
    {
        $this->at('/sites/ops/styleguide/components');
        Blade::render('<x-db.page-head title="Components" :trail="[[\'/about\', \'About\']]" />');
        $this->assertFalse(request()->attributes->has('db.tab_title'));
    }
}
