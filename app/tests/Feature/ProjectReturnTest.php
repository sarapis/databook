<?php

namespace Tests\Feature;

use App\Custom\ProjectReturn;
use Illuminate\Http\Request;
use Tests\TestCase;

/**
 * The way back to a project site from a shared page it links out to
 * (App\Custom\ProjectReturn): `?from={project}` leads the page's breadcrumbs with
 * that project. Only a REAL project slug counts; the value is a query string anyone
 * can type, so it never becomes an href or any text of its own.
 *
 * /glossary is the rendered page under test: it makes no api call and passes no
 * breadcrumbs of its own, so any crumb on it comes from ?from=.
 */
class ProjectReturnTest extends TestCase
{
    private function withQuery(string $uri): void
    {
        $this->app->instance('request', Request::create($uri));
    }

    public function test_a_real_project_leads_the_crumbs(): void
    {
        $this->withQuery('/titles?from=civil-service-reform');
        $crumbs = ProjectReturn::crumbs([['/', 'Home'], ['', 'Titles']]);
        $this->assertSame([route('project-site', ['project' => 'civil-service-reform']), 'Civil Service Reform'], $crumbs[0]);
        $this->assertSame([['/', 'Home'], ['', 'Titles']], array_slice($crumbs, 1));
        $this->assertSame([[route('project-site', ['project' => 'civil-service-reform']), 'Civil Service Reform']],
            ProjectReturn::crumbs(null), 'a page with no crumbs of its own gets just the way back');
    }

    public function test_an_unknown_missing_or_non_string_from_leaves_the_crumbs_unchanged(): void
    {
        $own = [['/', 'Home'], ['', 'Titles']];
        foreach (['/titles?from=nope', '/titles', '/titles?from[]=civil-service-reform', '/titles?from=',
                  '/titles?from=' . urlencode('<script>x</script>'), '/titles?from=CIVIL-SERVICE-REFORM'] as $uri) {
            $this->withQuery($uri);
            $this->assertNull(ProjectReturn::project(), $uri);
            $this->assertSame($own, ProjectReturn::crumbs($own), $uri);
            $this->assertNull(ProjectReturn::crumbs(null), $uri);
        }
    }

    public function test_the_rendered_crumb_links_the_project_and_an_unknown_value_never_reaches_the_page(): void
    {
        $this->get('/glossary?from=civil-service-reform')->assertOk()
            ->assertSee('class="db-breadcrumb is-project-trail"', false)
            ->assertSee('<a href="' . route('project-site', ['project' => 'civil-service-reform']) . '" class="db-crumb-project"><i class="bi bi-kanban" aria-hidden="true"></i> Civil Service Reform</a>', false);

        $page = $this->get('/glossary?from=' . urlencode('evil-slug-xyz'))->assertOk();
        $page->assertDontSee('class="db-breadcrumb"', false)->assertDontSee('evil-slug-xyz', false);

        $this->get('/glossary?from[]=civil-service-reform')->assertOk()->assertDontSee('class="db-breadcrumb"', false);
        $this->get('/glossary')->assertOk()->assertDontSee('class="db-breadcrumb"', false);
    }

    /**
     * Opened from the project, /titles kept the crumb only until the reader's first
     * filter, sort, page or Compare (reviewer, 2026-10-23): every way the page leads
     * to itself carries ?from=, and only a real project's.
     */
    public function test_the_titles_explorer_keeps_the_way_back_through_its_own_forms_and_links(): void
    {
        config(['apis.fapi_entry' => 'http://127.0.0.1:9']);   // refused at once: the unavailable path
        $back = route('project-site', ['project' => 'civil-service-reform']);

        $this->get('/titles?from=civil-service-reform')->assertOk()
            ->assertSee('<a href="' . $back . '" class="db-crumb-project"><i class="bi bi-kanban" aria-hidden="true"></i> Civil Service Reform</a>', false)
            ->assertSee('<input type="hidden" name="from" value="civil-service-reform">', false)
            ->assertSee('href="' . route('titles', ['from' => 'civil-service-reform']) . '#explorer">Clear', false);
        $this->get('/titles?from=evil-slug-xyz')->assertOk()
            ->assertDontSee('name="from"', false)->assertDontSee('evil-slug-xyz', false);

        $this->get('/titles/compare?from=civil-service-reform')->assertOk()
            ->assertSee('<input type="hidden" name="from" value="civil-service-reform">', false)
            ->assertSee('href="' . route('titles', ['from' => 'civil-service-reform']) . '">Titles</a>', false);
        $this->get('/titles/compare?from=nope')->assertOk()->assertDontSee('name="from"', false);

        $row = ['title_code' => '10251', 'title' => 'Clerical Associate', 'in_titles_dataset' => true, 'people' => 1,
                'share_of_people_pct' => 1, 'agencies' => 1, 'positions' => 1, 'positions_mean' => 1, 'provisionals' => 0,
                'open_postings' => 0, 'lists' => 0, 'ttl_median_days' => null];
        $result = ['totals' => ['titles' => 120, 'people' => 1, 'cl_year' => 2025, 'share_of_people_pct' => 1, 'positions' => 1,
                                'ps_publication' => null, 'prov_date' => null, 'jobs_as_of' => null],
                   'rows' => [$row], 'agencies' => []];
        $render = function (string $uri) use ($result) {
            $this->withQuery($uri);
            return view('partials.title-explorer-results', ['result' => $result, 'filters' => ['q' => 'clerk'],
                'routeName' => 'titles', 'csvUrl' => '#', 'limit' => 50])->render();
        };
        $html = $render('/titles?from=civil-service-reform&q=clerk');
        $this->assertStringContainsString('<input type="hidden" name="from" value="civil-service-reform">', $html, 'Compare');
        $this->assertStringContainsString(e(route('titles', ['q' => 'clerk', 'from' => 'civil-service-reform', 'offset' => 50])), $html, 'Next');
        $this->assertStringContainsString(e(route('titles', ['q' => 'clerk', 'from' => 'civil-service-reform', 'sort' => 'pay', 'dir' => 'desc', 'offset' => 0])), $html, 'sort');
        $plain = $render('/titles?from=nope&q=clerk');
        $this->assertStringNotContainsString('from=', $plain);
        $this->assertStringNotContainsString('name="from"', $plain);
    }
}
