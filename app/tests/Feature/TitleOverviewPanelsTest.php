<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * The title Overview's panels (2026-10-26, the title page redesign; Overview A) and the
 * rules the design canvas's data audit set for each: every panel says what is missing
 * rather than hide, and draws the many-agency, many-list and many-rate cases.
 */
class TitleOverviewPanelsTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];

    protected function setUp(): void
    {
        parent::setUp();
        config(['cache.default' => 'array']);
        Cache::flush();
    }

    protected function tearDown(): void
    {
        $this->stop();
        foreach ($this->files as $f)
            if (file_exists($f))
                unlink($f);
        parent::tearDown();
    }

    /** ⚠ A second stub while one runs leaves a `php -S` holding the runner's output open. */
    private function stop(): void
    {
        if ($this->server) {
            proc_terminate($this->server);
            proc_close($this->server);
            $this->server = null;
        }
    }

    /** Sanitation Worker (70112) on 2026-10-26, overridable per test. */
    private static function profile(array $summary = [], array $more = []): array
    {
        return array_merge([
            'available' => true, 'title_code' => '70112', 'promotes_to' => [], 'promotes_from' => [], 'spec' => null,
            'lists' => [['exam_no' => '2060', 'open_competitive' => true, 'list_agencies' => 1, 'published' => '2023-07-12',
                         'established' => '2024-02-28', 'latest_expiry' => '2028-02-28', 'names' => 31309]],
            'agencies' => [['title_code' => '70112', 'org_id' => 170010827, 'agency' => 'Department of Sanitation', 'people' => 7653,
                            'positions' => 6970, 'positions_min' => 47752, 'positions_mean' => 79186.85, 'positions_max' => 95316,
                            'provisionals' => null, 'open_postings' => null]],
            'summary' => array_merge([
                'title_code' => '70112', 'title' => 'SANITATION WORKER', 'held_at' => 'Department of Sanitation', 'in_titles_dataset' => true,
                'people' => 7653, 'salaried' => 7653, 'people_agencies' => 1, 'agencies' => 1, 'positions' => 6970, 'positions_agencies' => 1,
                'positions_mean' => 79186.85, 'provisionals' => null, 'open_postings' => null, 'lists' => 1, 'list_eligibles' => 31309,
                'list_newest_established' => '2024-02-28', 'list_latest_expiry' => '2028-02-28', 'ttl_median_days' => 610, 'ttl_windows' => 1,
                'ttl_closed_windows' => 1, 'next_exam_open' => null, 'next_exam_close' => null, 'last_exam_close' => '2022-06-28',
                'exam_windows_5y' => 1, 'promo_windows_5y' => 0, 'ever_examined' => true, 'list_life_days' => 2905, 'lists_terminated' => 1,
                'certs_5y' => 35, 'cert_names_5y' => 54696, 'cert_vacancies_5y' => 4061, 'names_per_vacancy' => 13.5, 'eligibles_per_vacancy' => 7.7,
                'postings_seen' => 0, 'last_posting_closed' => null, 'jobs_seen_since' => '2026-03-17',
                'cl_year' => 2025, 'ps_publication' => '2026-05-12', 'prov_date' => '2026-08-31', 'jobs_as_of' => '2026-10-26'], $summary),
        ], $more);
    }

    private const ROW = ['Title Code' => '70112', 'Title Description' => 'SANITATION WORKER', 'Standard Hours' => '40.00',
        'Assignment Level' => '00', 'Minimum Salary Rate' => '47752.00', 'Maximum Salary Rate' => '95316.00',
        'wegov-org-name' => null, 'wegov-org-id' => null];

    /** GET /t/70112/overview against a stub api; the page's HTML. */
    private function overview(array $profile, ?array $rows = null, $people = null): string
    {
        $this->stop();
        $log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode([
            '/get/titles/70112' => ['rows' => $rows ?? [self::ROW]],
            '/get/titles/70112/profile' => $profile,
            '/get/titles/70112/stats-civillist_salaries_by_year' => $people ?? ['rows' => [
                ['year' => '2014', 'employees' => 6361], ['year' => '2025', 'employees' => 7653]]],
        ]));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
        return $this->get('/t/70112/overview')->assertOk()->getContent();
    }

    private static function text(string $html): string
    {
        // The page's own text: no style or script bodies, no header (it repeats the counts).
        $html = preg_replace('#<(style|script)\b.*?</\1>#s', '', $html);
        $i = strpos($html, 'id="title-at-a-glance"');
        return trim(preg_replace('/\s+/u', ' ', html_entity_decode(strip_tags($i === false ? $html : substr($html, $i)))));
    }

    public function test_the_overview_carries_schema_org_occupation_with_the_city_s_band_and_never_a_job_posting(): void
    {
        // SEO review 2026-12-01: title pages carried no structured data. Databook hires nobody: no JobPosting.
        $html = $this->overview(self::profile(['band_min' => 47752.0, 'band_max' => 95316.0]));
        preg_match_all('#<script type="application/ld\+json">(.*?)</script>#s', $html, $m);
        $ld = array_values(array_filter(array_map(fn ($j) => json_decode($j, true), $m[1]), fn ($d) => ($d['@type'] ?? '') === 'Occupation'));
        $this->assertCount(1, $ld, 'one Occupation');
        $this->assertSame('SANITATION WORKER', $ld[0]['name']);
        $this->assertSame('70112', $ld[0]['identifier']['value']);
        $this->assertSame(url('/t/70112/overview'), $ld[0]['url']);
        $this->assertSame([47752, 95316, 'USD', 'P1Y'], [(int) $ld[0]['estimatedSalary']['minValue'], (int) $ld[0]['estimatedSalary']['maxValue'],
            $ld[0]['estimatedSalary']['currency'], $ld[0]['estimatedSalary']['duration']]);
        $this->assertStringNotContainsString('JobPosting', $html);
        // No band on record: the occupation without a salary, never a $0 one.
        $html = $this->overview(self::profile(['band_min' => null, 'band_max' => null]));
        preg_match_all('#<script type="application/ld\+json">(.*?)</script>#s', $html, $m);
        $ld = array_values(array_filter(array_map(fn ($j) => json_decode($j, true), $m[1]), fn ($d) => ($d['@type'] ?? '') === 'Occupation'));
        $this->assertCount(1, $ld);
        $this->assertArrayNotHasKey('estimatedSalary', $ld[0]);
    }

    public function test_the_four_headline_figures_and_six_panels_render(): void
    {
        $t = self::text($this->overview(self::profile()));
        foreach (['People 7,653', 'Pay band $48K–$95K', 'Eligible list Until February 2028', 'Open postings None',
                  'Getting in', 'Who does it', 'Pay', 'Openings now', 'The work'] as $s)
            $this->assertStringContainsString($s, $t);
        $this->assertStringContainsString('6,361 in 2014, 7,653 in 2025', $t, 'the trend is not drawn from the series');
    }

    public function test_a_title_never_examined_says_so_and_draws_no_timeline(): void
    {
        // Community Assistant (56056) and 2,126 other titles: the common case.
        $html = $this->overview(self::profile(['ever_examined' => false, 'lists' => null, 'list_eligibles' => null,
            'ttl_median_days' => null, 'exam_windows_5y' => 0, 'certs_5y' => null], ['lists' => []]));
        $this->assertStringContainsString('no exam window, eligible list or certification', self::text($html));
        $this->assertStringNotContainsString('Each bar runs from a list', $html);
    }

    public function test_the_timeline_draws_five_lists_and_counts_the_rest(): void
    {
        // Police Officer (70210) has 30 active lists.
        $lists = [];
        for ($i = 0; $i < 7; $i++)
            $lists[] = ['exam_no' => (string)(5000 + $i), 'open_competitive' => $i % 2 == 0, 'list_agencies' => 1, 'published' => null,
                        'established' => '2025-0' . ($i + 1) . '-01', 'latest_expiry' => '2029-0' . ($i + 1) . '-01', 'names' => 100 + $i];
        $html = $this->overview(self::profile(['lists' => 7, 'list_eligibles' => 721], ['lists' => $lists]));
        $panel = explode('id="who-does-it"', explode('id="getting-in"', $html)[1])[0];
        $this->assertSame(5, substr_count($panel, 'class="tov-track"><span style="left:'), 'not five list bars');
        $this->assertStringContainsString('2 more lists on the Candidates tab', self::text($html));
        $this->assertStringContainsString('promotional', $html);
    }

    public function test_many_agencies_are_the_largest_five_and_the_rest_together(): void
    {
        $agencies = [];
        foreach ([487, 307, 224, 183, 175, 50, 40] as $i => $n)
            $agencies[] = ['title_code' => '70112', 'org_id' => 100 + $i, 'agency' => "Agency $i", 'people' => $n, 'positions' => null,
                           'positions_min' => null, 'positions_mean' => null, 'positions_max' => null, 'provisionals' => null, 'open_postings' => null];
        $t = self::text($this->overview(self::profile(['people' => 1466, 'people_agencies' => 7, 'agencies' => 7], ['agencies' => $agencies])));
        $this->assertMatchesRegularExpression('/2 other agencies\s*90\b/', $t);
        $this->assertStringContainsString('The largest five hold 94%', $t);
        $this->assertStringContainsString('at 7 agencies', $t);
    }

    public function test_pay_keeps_hourly_rates_off_the_yearly_axis_and_says_who_is_on_them(): void
    {
        // Monitor (12702): only $17–$18 lines; all 11,466 people on non-yearly rates; nothing budgeted.
        $row = array_merge(self::ROW, ['Minimum Salary Rate' => '17.00', 'Maximum Salary Rate' => '18.00', 'Standard Hours' => '35.00']);
        $html = $this->overview(self::profile(['people' => 11466, 'salaried' => 0, 'positions' => null, 'positions_mean' => null]), [$row]);
        $t = self::text($html);
        $this->assertStringContainsString('The City lists $17.00–$18.00 an hour or a day', $t);
        $this->assertStringContainsString('All 11,466 people are on an hourly or daily rate', $t);
        $this->assertStringContainsString('No position is budgeted, so there is no budgeted mean', $t);
        $pay = explode('id="openings-now"', explode('id="pay"', $html)[1])[0];
        $this->assertStringNotContainsString('class="tov-track"', $pay, 'an hourly rate drew a yearly bar');
    }

    public function test_a_title_with_nothing_open_says_when_its_last_posting_closed(): void
    {
        $t = self::text($this->overview(self::profile(['postings_seen' => 4, 'last_posting_closed' => '2026-09-30'])));
        $this->assertStringContainsString('The last of the 4 Databook has seen since March 17, 2026 closed September 30, 2026', $t);
        $t = self::text($this->overview(self::profile()));
        $this->assertStringContainsString('Databook has seen none since March 17, 2026', $t);
    }

    public function test_open_postings_name_the_agencies_posting_most(): void
    {
        $a = fn ($name, $n) => ['title_code' => '70112', 'org_id' => null, 'agency' => $name, 'people' => 1, 'positions' => null,
            'positions_min' => null, 'positions_mean' => null, 'positions_max' => null, 'provisionals' => null, 'open_postings' => $n];
        $t = self::text($this->overview(self::profile(['open_postings' => 12], ['agencies' => [$a('B', 2), $a('A', 7), $a('C', 1), $a('D', 1), $a('E', 1)]])));
        $this->assertStringContainsString('12 postings open on NYC Jobs as published October 26, 2026: A 7, B 2, C 1 and 2 more agencies', $t);
    }

    public function test_with_no_spec_where_it_leads_is_left_out_and_the_work_says_why(): void
    {
        $html = $this->overview(self::profile());
        $this->assertStringNotContainsString('id="where-it-leads"', $html);
        $this->assertStringContainsString(e(\App\Custom\TitleTabCounts::NO_SPEC), $html);
        $this->assertStringContainsString('class="tov-doc is-empty"', $html);
    }

    public function test_an_unread_promotion_line_is_shown_in_the_specs_own_words(): void
    {
        $spec = ['title' => 'X', 'effective_date' => '2007-03-21', 'pages' => '2', 'duties' => 'Does the work.', 'typical_tasks' => null,
                 'qualifications' => 'A diploma.', 'lines_of_promotion' => 'From: A (1) B (2) To: C (3)', 'stated_class' => null,
                 'managerial' => false, 'source_file' => '70112.pdf'];
        $html = $this->overview(self::profile([], ['spec' => $spec]));
        $t = self::text($html);
        $this->assertStringContainsString('couldn’t read these lines of promotion unambiguously', $t);
        $this->assertStringContainsString('As the specification states it: From: A (1) B (2) To: C (3)', $t);
        $this->assertStringContainsString('read the full specification', $t);
    }

    public function test_an_entry_title_is_named_only_when_the_spec_says_from_none(): void
    {
        $spec = ['title' => 'X', 'effective_date' => '2007-03-21', 'pages' => '2', 'duties' => 'Does the work.', 'typical_tasks' => null,
                 'qualifications' => null, 'lines_of_promotion' => 'From: None To: Supervisor (Sanitation) (70150)', 'stated_class' => null,
                 'managerial' => false, 'source_file' => '70112.pdf'];
        $up = [['title_code' => '70150', 'title' => 'SUPERVISOR (SANITATION)', 'people' => 1186, 'open_postings' => null,
                'next_exam_close' => null, 'lists' => 1, 'positions_mean' => 113554.2]];
        $t = self::text($this->overview(self::profile([], ['spec' => $spec, 'promotes_to' => $up])));
        $this->assertStringContainsString('None: an entry title', $t);
        $this->assertMatchesRegularExpression('/SUPERVISOR \(SANITATION\)\s*1,186 people · \$113,554 budgeted mean/u', $t);
        $spec['lines_of_promotion'] = 'To: Supervisor (Sanitation) (70150)';
        $t = self::text($this->overview(self::profile([], ['spec' => $spec, 'promotes_to' => $up])));
        $this->assertStringNotContainsString('entry title', $t, 'an empty reading was called an entry title');
    }

    public function test_a_failed_profile_says_so_and_a_failed_series_draws_no_trend(): void
    {
        $html = $this->overview(['__status' => 500, '__body' => ['detail' => 'boom']]);
        $this->assertStringContainsString('could not be loaded', $html);
        $this->assertStringNotContainsString('id="getting-in"', $html);
        $html = $this->overview(self::profile(), null, ['__status' => 500, '__body' => []]);
        $this->assertStringNotContainsString('class="tov-spark"', $html);
        $this->assertStringContainsString('id="who-does-it"', $html);
    }

    public function test_pay_shows_the_published_band_beside_the_range_paid_and_a_mean_within_the_band(): void
    {
        // Civil Service Reform T7 (agency user's answers, 2026-10-31): which pay is which, and
        // the mean leaves out rates outside the band, saying how many.
        $html = $this->overview(self::profile(['salaried_mean_pay' => 61234.5, 'salaried_outside_band' => 12,
                                               'salaried_min_pay' => 31000, 'salaried_max_pay' => 112000]));
        $this->assertStringContainsString('Pay band', $html);
        $this->assertStringContainsString('published, a year', $html);
        $this->assertMatchesRegularExpression('/tov-label">Paid in 2025<.*\$31K–\$112K.*people in the title, Civil List 2025/s', $html);
        $this->assertStringContainsString('figure:title-70112.paid', $html);
        $this->assertStringContainsString('within the published band', $html);
        $this->assertStringContainsString('12 rates outside the band are left out of the average', $html);
        $this->assertStringContainsString('They are paid from $31,000 to $112,000, every yearly rate counted.', $html);
    }

    public function test_an_older_rollup_without_the_range_shows_no_paid_figure(): void
    {
        $html = $this->overview(self::profile());
        $this->assertStringNotContainsString('tov-label">Paid in', $html);
        $this->assertStringContainsString('Pay band', $html);
    }

    public function test_a_title_with_every_rate_outside_its_band_says_so_and_shows_no_average(): void
    {
        $html = $this->overview(self::profile(['salaried_mean_pay' => null, 'salaried_outside_band' => 40,
                                               'salaried_min_pay' => 120000, 'salaried_max_pay' => 140000]));
        $this->assertStringContainsString('within the published band, so there is no average', $html);
        $this->assertStringContainsString('all 40 are outside it, paid from $120,000 to $140,000.', $html);
        $this->assertStringNotContainsString('Civil List average $', $html);
    }
}
