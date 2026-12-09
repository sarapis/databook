<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * The compact title header (2026-10-26, the title page redesign): the rates as one block
 * whatever their shape (App\Custom\TitleRates), who holds the title, and a count on each
 * tab from the rollup (App\Custom\TitleTabCounts), Specification second.
 */
class TitleHeaderTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];

    /** Clerical Associate (10251)'s eight rate lines, as the City's titles dataset lists them. */
    private static function rows(): array
    {
        $rows = [];
        foreach ([['01', '16.77', '23.65', '39402', '55507'], ['02', '18.68', '24.22', '43899', '56872'],
                  ['03', '20.72', '29.15', '48631', '68509'], ['04', '22.79', '31.07', '53479', '73002']] as [$lv, $hl, $hh, $yl, $yh])
            foreach ([[$hl, $hh], [$yl, $yh]] as [$min, $max])
                $rows[] = ['Title Code' => '10251', 'Title Description' => 'CLERICAL ASSOCIATE', 'Standard Hours' => '35.00',
                    'Assignment Level' => $lv, 'Minimum Salary Rate' => $min, 'Maximum Salary Rate' => $max,
                    'wegov-org-name' => 'District Council 37', 'wegov-org-id' => '170020001'];
        return $rows;
    }

    /** Its rollup summary on 2026-10-26, the fields the header reads. */
    private const PROFILE = ['available' => true, 'title_code' => '10251', 'agencies' => [], 'spec' => null,
        'promotes_to' => [], 'promotes_from' => [], 'lists' => [],
        'summary' => ['title_code' => '10251', 'title' => 'CLERICAL ASSOCIATE', 'held_at' => 'Department of Social Services',
            'agencies' => 59, 'people_agencies' => 54, 'positions' => 2249, 'open_postings' => 24, 'lists' => 3, 'exam_windows_5y' => 1, 'people' => 2763,
            'list_eligibles' => 3730, 'provisionals' => 0]];

    protected function setUp(): void
    {
        parent::setUp();
        config(['cache.default' => 'array']);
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

    public function test_a_multi_rate_title_shows_its_levels_on_one_yearly_axis_and_its_hourly_rate_apart(): void
    {
        $this->api(['/get/titles/10251' => ['rows' => self::rows()], '/get/titles/10251/profile' => self::PROFILE]);
        $page = $this->get('/t/10251/positions')->assertOk();
        $page->assertSee('Salary rate · 4 ranges', false);
        $page->assertSee('$39,402', false)->assertSee('$73,002 a year', false);
        $page->assertSee('Also $16.77–$31.07 an hour or a day', false);
        $this->assertSame(4, substr_count($page->getContent(), 'class="db-title-rate-bars"') ? substr_count(
            explode('</div>', explode('class="db-title-rate-bars"', $page->getContent())[1])[0], '<span') : 0);
        $page->assertSee('All 8 rate lines');
        // where people hold it (people_agencies), as the Overview's strip counts: never the 59 that
        // also counts agencies with only a budgeted position
        $page->assertSee('Held at 54 agencies, most at Department of Social Services', false);
        $page->assertDontSee('Held at 59 agencies', false);
        $page->assertSee('35 hours a week');
        $page->assertDontSee('salariesChart', false);   // the chart left the header for the Overview and Employees
    }

    public function test_each_tab_shows_the_rollups_count_and_specification_comes_second(): void
    {
        $this->api(['/get/titles/10251' => ['rows' => self::rows()], '/get/titles/10251/profile' => self::PROFILE]);
        $html = $this->get('/t/10251/positions')->assertOk()->getContent();
        $nav = explode('</nav>', explode('aria-label="Title sections"', $html)[1])[0];
        $this->assertMatchesRegularExpression('/Overview<\/a>\s*<a[^>]*>Specification(<span class="db-tab-count">none<\/span>)?<\/a>/', $nav);
        foreach (['Positions' => '2,249', 'Job Opportunities' => '24', 'Exams' => '1 in 5 yrs', 'Employees' => '2,763',
                  'Candidates' => '3,730', 'Provisionals' => '0'] as $tab => $n)
            $this->assertStringContainsString($tab . '<span class="db-tab-count">' . $n . '</span>', $nav, $tab);
        // An empty tab stays a link, in grey.
        $this->assertMatchesRegularExpression('/class="db-tab\s+is-empty\s*"[^>]*>Provisionals/', $nav);
    }

    public function test_a_title_with_no_specification_greys_the_tab_and_says_why(): void
    {
        // 70210 (Police Officer) on 2026-10-26: a loaded profile, no specification on record.
        $this->api(['/get/titles/10251' => ['rows' => self::rows()], '/get/titles/10251/profile' => self::PROFILE]);
        // (The Overview's own sentence is TitleOverviewPanelsTest's: its view needs the full summary.)
        $html = $this->get('/t/10251/positions')->assertOk()->getContent();
        $nav = explode('</nav>', explode('aria-label="Title sections"', $html)[1])[0];
        $hint = e(\App\Custom\TitleTabCounts::NO_SPEC);
        $this->assertMatchesRegularExpression('/class="db-tab\s+is-empty\s*"[^>]*title="' . preg_quote($hint, '/') . '"[^>]*>Specification/', $nav);

        // A title WITH a specification: the tab is a plain tab, no hint, no count.
        $withSpec = self::PROFILE;
        $withSpec['spec'] = ['title' => 'CLERICAL ASSOCIATE', 'effective_date' => '2019-01-01', 'pages' => 2,
            'duties' => 'Performs clerical work.', 'typical_tasks' => '', 'qualifications' => '1. A diploma.',
            'lines_of_promotion' => '', 'stated_class' => '', 'managerial' => false, 'source_file' => 'x.pdf'];
        $this->api(['/get/titles/10251' => ['rows' => self::rows()], '/get/titles/10251/profile' => $withSpec]);
        Cache::flush();
        $html = $this->get('/t/10251/positions')->assertOk()->getContent();
        $nav = explode('</nav>', explode('aria-label="Title sections"', $html)[1])[0];
        $this->assertMatchesRegularExpression('/<a class="db-tab\s*"[^>]*>Specification<\/a>/', $nav);
        $this->assertStringNotContainsString($hint, $html);
    }

    public function test_a_failed_profile_shows_no_counts_never_zeros(): void
    {
        $this->api(['/get/titles/10251' => ['rows' => self::rows()],
            '/get/titles/10251/profile' => ['__status' => 500, '__body' => ['detail' => 'boom']]]);
        $html = $this->get('/t/10251/positions')->assertOk()->getContent();
        $this->assertStringNotContainsString('db-tab-count', $html);
        $this->assertStringNotContainsString('is-empty', $html);
        $this->assertStringNotContainsString(e(\App\Custom\TitleTabCounts::NO_SPEC), $html, 'a failed call is not "no specification"');
        // The rates come from the titles dataset, not the rollup: they still show.
        $this->assertStringContainsString('$73,002 a year', $html);
    }
}
