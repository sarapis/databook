<?php

namespace Tests\Feature;

use Illuminate\Support\Carbon;
use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * /jobs-exams carries its open and upcoming exams in the HTML (App\Custom\ExamsNow; SEO review
 * 2026-12-01): a crawler that runs no script (GPTBot, ClaudeBot, OAI-SearchBot) read a spinner
 * and no exam. The script still redraws them; the api down, the page renders as before.
 */
class ExamsNowTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];

    protected function setUp(): void
    {
        parent::setUp();
        config(['cache.default' => 'array', 'apis.fapi_entry' => 'http://127.0.0.1:1']);
        Cache::flush();
        Carbon::setTestNow(Carbon::create(2026, 12, 1, 12, 0, 0, 'America/New_York'));
    }

    protected function tearDown(): void
    {
        Carbon::setTestNow();
        if ($this->server)
            self::stopStubApi($this->server);
        foreach ($this->files as $f)
            if (file_exists($f))
                unlink($f);
        parent::tearDown();
    }

    private function api(array $routes): void
    {
        $this->files[] = $log = tempnam(sys_get_temp_dir(), 'apirec');
        $this->files[] = $r = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function row(string $no, string $title, string $code, string $open, string $close, array $more = []): array
    {
        return $more + ['exam_number' => $no, 'exam_title' => $title, 'title_code' => $code,
            'application_period_start' => "{$open}T00:00:00.000", 'application_period_end_date' => "{$close}T00:00:00.000",
            'open_competitive_promotion' => 'Open Competitive', 'noe_url' => "https://a856-exams.nyc.gov/OASysWeb/noe/2027{$no}000.pdf",
            'notice' => ['job_summary' => 'long AI text that is not printed server-side']];
    }

    public function test_the_open_and_upcoming_exams_are_in_the_html_with_their_title_links(): void
    {
        $this->api(['/get/exams' => ['as_of' => '2026-07-22', 'rows' => [
            $this->row('7316', 'Police Officer', '70210', '2026-12-01', '2026-12-14',
                ['title_context' => ['last_offered' => '2026-11-16', 'list_names' => 42376, 'lists' => 31, 'positions' => 21405]]),
            $this->row('7100', 'Fire Fighter', '70310', '2027-01-05', '2027-01-25'),
            $this->row('6001', 'Closed Exam', '10001', '2026-10-01', '2026-10-20'),
            $this->row('7200', '<script>x</script>', '../x', '2027-02-01', '2027-02-20'),
        ]]]);
        $html = $this->get('/jobs-exams')->assertOk()->getContent();
        $now = substr($html, strpos($html, 'id="now-cards"'), strpos($html, 'id="future-header"') - strpos($html, 'id="now-cards"'));
        $this->assertStringContainsString('<a href="' . url('/t/70210/overview') . '">Police Officer</a>', $now);
        $this->assertStringContainsString('Apply by <strong>December 14, 2026</strong>', $now);
        $this->assertStringContainsString('42,376 names on 31 lists', $now);
        $this->assertStringContainsString('https://a856-exams.nyc.gov/OASysWeb/noe/20277316000.pdf', $now);
        $future = substr($html, strpos($html, 'id="future-list"'));
        $this->assertStringContainsString('<a href="' . url('/t/70310/overview') . '">Fire Fighter</a>', $future);
        $this->assertStringContainsString('January 5, 2027 – January 25, 2027', $future);
        $this->assertLessThan(strpos($future, '&lt;script&gt;'), strpos($future, 'Fire Fighter'), 'by open date');
        $this->assertStringNotContainsString('<script>x</script>', $html, 'City text printed as text');
        $this->assertStringNotContainsString('/t/../x', $html, 'only a title code becomes a link');
        $this->assertStringNotContainsString('Closed Exam', $html, 'a closed window is the full schedule\'s, not these');
        $this->assertStringContainsString('id="now-count">1<', $html);
        $this->assertStringContainsString('id="future-count">2<', $html);
        $this->assertMatchesRegularExpression('/id="exams-loading" class="exams-loading" style="display:none"/', $html);
    }

    public function test_with_the_api_down_the_page_renders_as_before(): void
    {
        $html = $this->get('/jobs-exams')->assertOk()->getContent();
        $this->assertMatchesRegularExpression('/id="exams-loading" class="exams-loading">/', $html, 'the spinner, for the script');
        $this->assertStringContainsString('id="now-header" style="display:none"', $html);
        $this->assertStringContainsString('<div class="exams-now-grid" id="now-cards">', $html);
    }
}
