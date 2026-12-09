<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * The Exams and Candidates tabs (2026-10-26, the title page redesign): each exam from its
 * window to its list on one time line, never-given windows drawn hollow and never "no list
 * found", and one card per active list with the credits its names claim.
 */
class TitleExamsCandidatesTest extends TestCase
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
        if ($this->server) {
            proc_terminate($this->server);
            proc_close($this->server);
        }
        foreach ($this->files as $f)
            if (file_exists($f))
                unlink($f);
        parent::tearDown();
    }

    /** Sanitation Worker's (70112) active list on 2026-10-26, overridable. */
    private static function list(array $l = []): array
    {
        return array_merge(['exam_no' => '2060', 'open_competitive' => true, 'list_agencies' => 1, 'published' => '2023-07-12',
            'established' => '2024-02-28', 'latest_expiry' => '2028-02-28', 'names' => 31309,
            'residency' => 26936, 'veteran' => 704, 'legacy' => 197], $l);
    }

    private function page(string $tab, array $lists, array $windows = []): string
    {
        $profile = ['available' => true, 'title_code' => '70112', 'agencies' => [], 'spec' => null, 'promotes_to' => [], 'promotes_from' => [],
            'lists' => $lists, 'summary' => ['title_code' => '70112', 'people' => 7653, 'lists' => count($lists),
                'list_eligibles' => array_sum(array_column($lists, 'names')), 'list_latest_expiry' => '2028-02-28',
                'next_exam_close' => null, 'last_exam_close' => '2022-06-28', 'ever_examined' => true,
                'ttl_median_days' => 610, 'ttl_windows' => 1, 'ttl_closed_windows' => 1, 'certs_5y' => 35, 'cert_names_5y' => 54696,
                'cert_vacancies_5y' => 4061, 'names_per_vacancy' => 13.5, 'list_life_days' => 2905, 'lists_terminated' => 1]];
        $log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode([
            '/get/titles/70112' => ['rows' => [['Title Code' => '70112', 'Title Description' => 'SANITATION WORKER', 'Standard Hours' => '40.00',
                'Assignment Level' => '00', 'Minimum Salary Rate' => '47752.00', 'Maximum Salary Rate' => '95316.00',
                'wegov-org-name' => null, 'wegov-org-id' => null]]],
            '/get/titles/70112/profile' => $profile,
            '/get/titles/70112/time-to-list' => ['available' => true, 'title_code' => '70112', 'windows' => $windows,
                'joined' => 1, 'median_days' => 610, 'closed_windows' => count($windows), 'open_windows' => 0, 'built_at' => '2026-10-26'],
        ]));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
        return $this->get("/t/70112/$tab")->assertOk()->getContent();
    }

    private static function window(string $key, string $kind, string $closed, ?string $established, ?int $days, ?int $names): array
    {
        return ['exam_key' => $key, 'exam_title' => 'Sanitation Worker', 'kind' => $kind, 'opened' => $closed, 'closed' => $closed,
                'established' => $established, 'days' => $days, 'candidates' => $names, 'list_source' => 'active', 'built_at' => '2026-10-26', 'open' => false];
    }

    public function test_each_exam_runs_from_its_window_to_its_list_and_a_canceled_one_is_never_given(): void
    {
        $html = $this->page('exams', [self::list(['exam_no' => '2060'])], [
            self::window('2060', 'Open Competitive', '2022-06-28', '2024-02-28', 610, 31309),
            self::window('0186', 'CANCELED', '2020-06-23', null, null, null)]);
        $tl = explode('</section>', explode('id="exam-timeline"', $html)[1])[0];
        $this->assertSame(2, substr_count($tl, 'class="db-exam-row"'), 'the window and its list are not one row');
        $this->assertMatchesRegularExpression('/class="db-exam-window\s+is-never\s*"/', $tl, 'the canceled window is not drawn hollow');
        $this->assertStringContainsString('Exam 0186 · canceled', $tl);
        $this->assertStringContainsString('never given', $tl);
        $this->assertStringContainsString('31,309 names', $tl);
        $this->assertSame(1, substr_count($tl, 'class="db-exam-gap"'), 'a canceled window drew a time to list');
        // The windows table says the same, never "No list found" for a window never given.
        $this->assertStringContainsString('Canceled: never given', $html);
        $this->assertStringContainsString('<p class="db-tab-lead">No new exam is scheduled. The last window linked to this title closed June 28, 2022.</p>', $html);
        $this->assertMatchesRegularExpression('/610 days\s*<\/strong>\s*<span>median over 1 of 1 closed windows/', $html);
    }

    public function test_a_list_with_no_linked_window_still_has_its_row_and_the_timeline_keeps_eight(): void
    {
        $lists = [];
        for ($i = 0; $i < 10; $i++)
            $lists[] = self::list(['exam_no' => (string)(3000 + $i), 'established' => '2025-0' . min(9, $i + 1) . '-01', 'names' => 100 + $i]);
        $html = $this->page('exams', $lists);
        $tl = explode('</section>', explode('id="exam-timeline"', $html)[1])[0];
        $this->assertSame(8, substr_count($tl, 'class="db-exam-row"'));
        $this->assertStringContainsString('The eight most recent of 10;', $tl);
        $this->assertSame(0, substr_count($tl, 'db-exam-window'), 'a list without a linked window drew one');
    }

    public function test_windows_ahead_never_push_the_active_lists_off_the_line(): void
    {
        // Police Officer (70210): eight windows ahead on DCAS's schedule, 30 active lists.
        $ahead = [];
        for ($i = 0; $i < 8; $i++) {
            $w = self::window((string)(7300 + $i), 'Open Competitive', '2027-0' . ($i + 1) . '-20', null, null, null);
            $w['opened'] = '2027-0' . ($i + 1) . '-01';
            $w['open'] = true;
            $ahead[] = $w;
        }
        $lists = [];
        for ($i = 0; $i < 6; $i++)
            $lists[] = self::list(['exam_no' => (string)(6300 + $i), 'established' => '2025-0' . ($i + 1) . '-01', 'names' => 1000 + $i]);
        $html = $this->page('exams', $lists, $ahead);
        $tl = explode('</section>', explode('id="exam-timeline"', $html)[1])[0];
        $this->assertSame(2, substr_count($tl, 'opens '), 'not the next two windows ahead');
        $this->assertStringContainsString('opens January 1, 2027', $tl);
        $this->assertSame(6, substr_count($tl, ' names</span>'), 'the active lists were pushed off the line');
        $this->assertStringContainsString('The next two windows ahead and the most recent exams of 14;', $tl);
    }

    public function test_a_window_closed_within_a_year_has_no_list_yet_never_no_list_found(): void
    {
        $recent = date('Y-m-d', strtotime('-60 days'));
        $html = $this->page('exams', [], [self::window('7314', 'Open Competitive', $recent, null, null, null),
            self::window('5001', 'Open Competitive', '2023-01-20', null, null, null)]);
        $tl = explode('</section>', explode('id="exam-timeline"', $html)[1])[0];
        $this->assertStringContainsString('no list yet', $tl);
        $this->assertStringContainsString('no list found', $tl, 'an old window with no list is no longer said');
        $this->assertStringContainsString('No list yet', explode('id="time-to-list"', $html)[1]);
    }

    public function test_each_active_list_is_a_card_with_the_credits_its_names_claim(): void
    {
        $html = $this->page('candidates', [self::list(), self::list(['exam_no' => '5108', 'open_competitive' => false, 'list_agencies' => 3,
            'published' => null, 'names' => 16, 'residency' => 9, 'veteran' => 0, 'legacy' => 0])]);
        $cards = explode('</section>', explode('id="active-lists"', $html)[1])[0];
        $this->assertSame(2, substr_count($cards, 'class="db-list-card"'));
        $t = preg_replace('/\s+/u', ' ', html_entity_decode(strip_tags($cards)));
        $this->assertStringContainsString('Open competitive Exam 2060 · 31,309 names', $t);
        $this->assertMatchesRegularExpression('/In use until\s*February 28, 2028/', $t);
        $this->assertStringContainsString('residency 26,936 (86%) · veterans 704 (2%) · legacy 197 (1%)', $t);
        $this->assertStringContainsString('Promotion · 3 agencies Exam 5108 · 16 names', $t);
        $this->assertSame(1, substr_count($t, 'Published'), 'a list with no published date printed a dash row');
    }

    public function test_each_list_says_how_far_certification_has_gone_and_how_long_it_has_left(): void
    {
        // 2026-10-27: certifications from list_certification (through title_list); a list
        // never certified says so; one without the build's columns yet draws no such rows.
        \Carbon\Carbon::setTestNow('2026-10-27');
        $html = $this->page('candidates', [
            self::list(['certs' => 35, 'last_certified' => '2026-09-30', 'reached' => 21480]),
            self::list(['exam_no' => '5108', 'open_competitive' => false, 'names' => 16, 'certs' => 0, 'last_certified' => null, 'reached' => null]),
            self::list(['exam_no' => '7001', 'names' => 5]),
        ]);
        $cards = explode('class="db-list-card"', explode('</section>', explode('id="active-lists"', $html)[1])[0]);
        $t = fn ($i) => preg_replace('/\s+/u', ' ', html_entity_decode(strip_tags($cards[$i])));
        $this->assertMatchesRegularExpression('/Certified\s*35 times, latest September 30, 2026/', $t(1));
        $this->assertMatchesRegularExpression('/Reached\s*list number 21,480/', $t(1));
        $this->assertStringContainsString('about 16 months left', $t(1));
        $this->assertMatchesRegularExpression('/Certified\s*not yet/', $t(2));
        $this->assertStringNotContainsString('Reached', $t(2));
        $this->assertStringNotContainsString('Certified', $t(3), 'no certification columns yet: no rows, never "not yet"');
        \Carbon\Carbon::setTestNow();
    }

    public function test_a_title_with_no_active_list_draws_no_cards(): void
    {
        $html = $this->page('candidates', []);
        $this->assertStringNotContainsString('id="active-lists"', $html);
        $this->assertStringContainsString('No active eligible list is on record for this title.', $html);
    }
}
