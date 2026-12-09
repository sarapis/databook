<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * The Workforce tab's EEPC audits (owner, 2026-10-29): the EEPC's own index of its reports,
 * each with the text pdf-ocr read from its PDF, then the Government Publications Listing's
 * filing steps. api/tests/test_eepc_reports.py holds the api side.
 */
class OrgWorkforceEepcTest extends TestCase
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

    private const SHA = 'a8873468c923ff7297654b34629b6dc48b3bf80768cf014dc244038b89bdfe5c';

    private static function audit(array $more = []): array
    {
        return array_merge(['report_key' => 'k1', 'name' => 'Audit/Compliance Monitoring ending May 9, 2013', 'report_type' => 'audit',
            'subject' => 'eeo', 'subject_label' => 'Equal employment opportunity', 'report_year' => 2013, 'period_start' => null,
            'period_end' => null, 'link' => 'https://www.nyc.gov/assets/eepc/downloads/pdf/841_DOT_2013.pdf', 'host' => 'nyc.gov',
            'status' => 'ok', 'sha256' => self::SHA, 'pages' => 5, 'scanned' => 'yes', 'has_text' => true], $more);
    }

    private function page(?array $eepc): string
    {
        $log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode([
            '/get/orgs/profile/170010841' => ['rows' => [['id' => 170010841, 'name' => 'Department of Transportation',
                'type' => 'Mayoral Agency', 'parent_id' => null]]],
            '/get/orgs/workforce/170010841' => ['available' => true, 'fiscal_years' => [], 'titles' => [], 'civil_list' => [],
                'demographics' => null, 'civil_service_titles' => null, 'eepc_audits' => $eepc],
        ]));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port", 'apis.fapi_public_entry' => 'https://api.example.test']);
        return $this->get('/o/170010841-department-of-transportation/workforce')->assertOk()->getContent();
    }

    public function test_each_audit_reads_its_own_words_from_the_eepcs_pdf(): void
    {
        $html = $this->page(['reports' => ['audits' => [
                self::audit(),
                self::audit(['report_key' => 'k2', 'name' => "Audit Rev, Eval and Monitoring of DOT's Employment Prac. from 1.1.2014 to 12.31.2017",
                    'report_year' => 2019, 'period_start' => '2014-01-01', 'period_end' => '2017-12-31', 'host' => 'publications-portal',
                    'link' => 'https://a860-gpp.nyc.gov/concern/nyc_government_publications/7w62f964k', 'status' => 'portal',
                    'sha256' => null, 'pages' => null, 'scanned' => null, 'has_text' => false]),
            ], 'count' => 2, 'first_year' => 2013, 'with_text' => 1, 'on_portal' => 1],
            'documents' => [], 'count' => 0, 'years' => []]);
        $this->assertStringContainsString('<strong>2</strong> audits of this organization since 2013', $html);
        $this->assertStringContainsString('data-sha="' . self::SHA . '"', $html);
        $this->assertStringContainsString('The audit’s own words', $html);
        $this->assertStringContainsString('5 pages, scanned', $html);
        $this->assertStringContainsString('Period audited: January 1, 2014 – December 31, 2017', $html);
        $this->assertStringContainsString('Government Publications Portal, which Databook can’t read yet', $html);
        $this->assertSame(1, substr_count($html, 'class="eepc-text"'), 'a report with no text offers none');
        $this->assertStringContainsString('"https:\/\/api.example.test\/get\/eepc\/report-text\/"', $html);
        $this->assertStringNotContainsString('Filing history', $html, 'no filing steps, no empty history');
    }

    public function test_the_filing_history_stays_and_opens_when_it_is_all_there_is(): void
    {
        $html = $this->page(['reports' => null, 'documents' => [['date' => '2013-05-09', 'title' => 'May 9, 2013 DOT Compliance', 'step' => 'Compliance certificate']],
            'count' => 1, 'years' => ['2013']]);
        $this->assertStringContainsString('<details class="mt-3" open>', $html);
        $this->assertStringContainsString('The listing ends in March 2020.', $html);
        $this->assertStringNotContainsString('The audit’s own words', $html);
    }

    public function test_no_audits_draws_no_section(): void
    {
        $this->assertStringNotContainsString('id="eepc-audits"', $this->page(null));
    }
}
