<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * The way back to a project site (js/db-project-trail.js): a site's pages record the
 * project and the paths its "Use the data" menu opens; every other page draws its own
 * breadcrumbs (hidden where the page's section hides them) and a slot for the "Back to the
 * project" link, so the script can lead them with the project on a page under that menu.
 * The script's own checks are exercised in a real browser: scripts/headless/verify_project_trail.py.
 */
class ProjectTrailTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];

    protected function setUp(): void
    {
        parent::setUp();
        config(['apis.fapi_entry' => 'http://127.0.0.1:1', 'cache.default' => 'array']);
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

    private function api(array $routes): void
    {
        $log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function live(): array
    {
        $live = json_decode(file_get_contents(base_path('tests/stubs/project-site-live.json')), true);
        $live['manifest']['project']['artifacts'] = [
            ['slug' => 'contracts', 'title' => 'Contracts', 'route' => 'research.digital-reform.contracts'],
            ['slug' => 'explorer', 'title' => 'Titles explorer', 'route' => 'titles'],
            ['slug' => 'jobs', 'title' => 'Jobs', 'route' => 'jobs'],
        ];
        return $live + ['comments' => ['questions' => [], 'documents' => []]];
    }

    public function test_a_sites_page_records_the_project_and_only_the_paths_its_data_menu_opens(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live()]);
        $html = $this->get('/sites/digital-services/questions')->assertOk()->getContent();
        $this->assertMatchesRegularExpression('#id="psSite" data-project="digital-services"#', $html);
        $this->assertStringContainsString('data-trail-name="Digital Services"', $html);
        // the Databook pages it links out to, as paths; never its own pages (Contracts is one)
        $this->assertStringContainsString('data-trail-data="[&quot;/titles&quot;,&quot;/jobs&quot;]"', $html);
        // ...and the page's own name, for the strip's "← <page>"; '' on Home, where the project's name is that step
        $this->assertMatchesRegularExpression('#data-trail-here="Questions"#', $html);
        $home = $this->get('/sites/digital-services')->getContent();
        $this->assertStringContainsString('data-trail-here=""', $home);
    }

    public function test_a_preview_records_nothing(): void
    {
        $frame = file_get_contents(resource_path('views/project-site/_frame.blade.php'));
        $this->assertMatchesRegularExpression('#@unless\(\$preview\) data-trail-name=#', $frame);
    }

    public function test_a_data_page_draws_its_hidden_crumbs_and_the_slot_for_the_way_back(): void
    {
        // /titles hides its crumbs (its section has a page menu); the script may show them
        $html = $this->get('/titles')->assertOk()->getContent();
        $this->assertMatchesRegularExpression('#<nav class="db-breadcrumb" aria-label="breadcrumb" data-page-crumbs\s+hidden\s*>#', $html);
        $this->assertStringContainsString('<a href="' . route('titles') . '">Titles</a>', $html);
        $this->assertStringContainsString('<div class="db-project-back" data-project-back hidden></div>', $html);
        $this->assertSame(1, substr_count($html, 'js/db-project-trail.js'), 'the script, once');
    }

    public function test_opened_with_from_the_crumbs_show_and_say_they_are_already_led(): void
    {
        $html = $this->get('/titles?from=civil-service-reform')->assertOk()->getContent();
        $this->assertMatchesRegularExpression('#data-page-crumbs\s+data-from-project="civil-service-reform"\s*>#', $html);
        // drawn as the project's strip: its name in orange, an orange › before Databook's own crumbs
        $this->assertMatchesRegularExpression('#<nav class="db-breadcrumb is-project-trail"#', $html);
        $this->assertMatchesRegularExpression('#class="db-crumb-project"><i class="bi bi-kanban" aria-hidden="true"></i> Civil Service Reform</a>\s*<span class="db-breadcrumb-sep db-crumb-project-sep">›</span>#u', $html);
        // a value that is not a project leads nothing and claims nothing
        $html = $this->get('/titles?from=%22%3E%3Cb%3Ex')->assertOk()->getContent();
        $this->assertStringNotContainsString('data-from-project', $html);
        $this->assertStringNotContainsString('is-project-trail', $html);
    }

    public function test_both_layouts_load_the_script(): void
    {
        $layout = file_get_contents(resource_path('views/layout.blade.php'));
        $this->assertSame(2, substr_count($layout, "asset('js/db-project-trail.js')"), 'the shell and the classic page');
    }

    public function test_the_navy_strips_colours_go_only_where_its_navy_does(): void
    {
        // In the signed-in shell the hero is a boxed card and the strip stays light: a
        // colour rule wider than the navy one painted light-on-dark tints on the light box.
        $css = file_get_contents(public_path('css/databook-components.css'));
        $css = preg_replace('#/\*.*?\*/#s', '', $css);
        preg_match_all('#body:has\(\.db-hero\)[^,{]*\.is-project-trail#', $css, $m);
        $this->assertGreaterThanOrEqual(8, count($m[0]), 'the navy rules are where this test looks');
        foreach ($m[0] as $sel)
            $this->assertSame('body:has(.db-hero) .container > .is-project-trail', $sel);
        // ...and the light strip in the classic header lines up with the page's content
        $this->assertMatchesRegularExpression('#\.db-chrome > \.container > \.is-project-trail \{ margin-left: calc\(var\(--bs-gutter-x, 1\.5rem\) \* \.5\)#', $css);
    }

    public function test_a_title_address_keeps_its_query_on_the_way_to_the_overview(): void
    {
        $this->get('/t/70210?from=civil-service-reform')
            ->assertRedirect(route('titleSection', ['id' => '70210', 'section' => 'overview', 'from' => 'civil-service-reform']));
    }
}
