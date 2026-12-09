<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * The Specification tab and each table tab's lead (2026-10-26, the title page redesign):
 * the spec's sections as text beside the document, and the newest fact a tab holds.
 */
class TitleSpecificationTabTest extends TestCase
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

    /** Sanitation Worker's spec as build_title_specs extracted it (api/seed/title_specs.csv). */
    private const SPEC = ['title' => 'THE SANITATION SERVICE [010] SANITATION WORKER', 'effective_date' => '2007-03-21', 'pages' => '2',
        'duties' => 'Under direct supervision, performs the work and prepares and operates various types of equipment involved in street cleaning, wa ste collection, recycling collection, snow removal, encumbrance removal and waste disposal; performs related work.',
        'typical_tasks' => 'Follows route sheet of assigned work area; loads and unloads waste materials and bulk items.',
        'qualifications' => '1. A four- year high school diploma or its educational equivalent. 2. There are certain medical, physical and age requirements. License Requirement A valid New York State Class A or B Commercial Driver License (CDL).',
        'lines_of_promotion' => 'From: None To: Supervisor (Sanitation) (70150)', 'stated_class' => null, 'managerial' => false, 'source_file' => '70112.pdf'];

    private function page(string $tab, $profile): string
    {
        $log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode([
            '/get/titles/70112' => ['rows' => [['Title Code' => '70112', 'Title Description' => 'SANITATION WORKER', 'Standard Hours' => '40.00',
                'Assignment Level' => '00', 'Minimum Salary Rate' => '47752.00', 'Maximum Salary Rate' => '95316.00',
                'wegov-org-name' => null, 'wegov-org-id' => null]]],
            '/get/titles/70112/profile' => $profile,
        ]));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
        return $this->get("/t/70112/$tab")->assertOk()->getContent();
    }

    private static function profile(array $more = [], array $summary = []): array
    {
        return array_merge(['available' => true, 'title_code' => '70112', 'agencies' => [], 'lists' => [], 'spec' => self::SPEC,
            'promotes_from' => [], 'promotes_to' => [['title_code' => '70150', 'title' => 'SUPERVISOR (SANITATION)', 'people' => 1186,
                'open_postings' => null, 'next_exam_close' => null, 'lists' => 1, 'positions_mean' => 113554.2]],
            'summary' => array_merge(['title_code' => '70112', 'people' => 7653, 'salaried' => 7653, 'people_agencies' => 1, 'cl_year' => 2025,
                'positions' => 6970, 'positions_agencies' => 1, 'positions_mean' => 79186.85, 'ps_publication' => '2026-05-12',
                'open_postings' => null, 'jobs_as_of' => '2026-10-26', 'postings_seen' => 0, 'last_posting_closed' => null,
                'jobs_seen_since' => '2026-03-17', 'lists' => 1, 'list_eligibles' => 31309, 'list_latest_expiry' => '2028-02-28',
                'provisionals' => null, 'prov_date' => '2026-08-31'], $summary)], $more);
    }

    public function test_the_spec_reads_as_sections_beside_the_document_which_is_the_authority(): void
    {
        $html = $this->page('description', self::profile());
        foreach (['Duties and responsibilities', 'Examples of typical tasks', 'Qualification requirements', 'Lines of promotion',
                  'effective March 21, 2007', '2 pages', 'the document</a> below is the authority', 'id="spec-document"',
                  'title-viewer.wegov.nyc/no-menu/?code=70112'] as $s)
            $this->assertStringContainsString($s, $html, $s);
        // "1. ... 2. ..." becomes a numbered list, its numbers dropped from the text.
        $this->assertMatchesRegularExpression('#<ol class="ps-3"><li>A four- year high school diploma or its educational equivalent\.</li><li>There are certain#', $html);
        $this->assertStringContainsString('>SUPERVISOR (SANITATION)</a>', $html);
    }

    public function test_a_spec_with_assignment_levels_reads_one_paragraph_per_level(): void
    {
        // Clerical Associate (10251): four levels described in turn (82 of 922 specs).
        $spec = self::SPEC;
        $spec['duties'] = 'This class of positions encompasses clerical activities. Assignment Level IVA is for the exclusive use of the Health and Hospitals Corporation. '
            . 'Assignment Level I Under supervision, performs clerical work. '
            . 'Assignment Level II Under supervision, performs responsible clerical work. In addition to performing duties of Assignment Level I at a responsible level, also files. '
            . 'Assignment Level IVA (In the Health and Hospitals Corporation only) Supervises a section.';
        $html = $this->page('description', self::profile(['spec' => $spec]));
        $this->assertStringContainsString('<p>This class of positions encompasses clerical activities. Assignment Level IVA is for the exclusive use of the Health and Hospitals Corporation.</p>', $html);
        $this->assertStringContainsString('In addition to performing duties of Assignment Level I at a responsible level, also files.</p>', $html, 'a mid-sentence level became a heading');
        $this->assertSame(3, substr_count($html, '<h4 class="h6 mt-3 mb-1 db-muted">'));
        $this->assertMatchesRegularExpression('#<h4 class="h6 mt-3 mb-1 db-muted">Assignment Level I</h4><p>Under supervision, performs clerical work.</p>#', $html);
        $this->assertStringContainsString('Assignment Level IVA</h4><p>(In the Health and Hospitals Corporation only) Supervises a section.</p>', $html);
    }

    public function test_a_scanned_spec_says_its_text_was_read_by_machine(): void
    {
        // The 11 scans with no text layer, read by pdf-ocr (scripts/title-specs/ocr_scanned_specs.py).
        $spec = self::SPEC;
        $spec['read_by'] = 'pdf-ocr 4e946e71f5ae372409175c218a7ec06771cdb7ff';
        $html = $this->page('description', self::profile(['spec' => $spec]));
        $this->assertStringContainsString('The PDF is a scan, so this text was read by machine', $html);
        $this->assertStringContainsString('pdf-ocr (Symbiosis Lab, MIT licence)', $html);
        $this->assertStringNotContainsString('so a word can come out split', $html);
        $plain = $this->page('description', self::profile());
        $this->assertStringContainsString('so a word can come out split', $plain);
        $this->assertStringNotContainsString('read by machine', $plain);
    }

    public function test_a_title_with_no_spec_says_so_and_still_shows_the_viewer(): void
    {
        $html = $this->page('description', self::profile(['spec' => null, 'promotes_to' => []]));
        $this->assertStringContainsString(e(\App\Custom\TitleTabCounts::NO_SPEC), $html);
        $this->assertStringNotContainsString('Duties and responsibilities', $html);
        $this->assertStringContainsString('title-viewer.wegov.nyc/no-menu/?code=70112', $html);
    }

    public function test_a_failed_profile_claims_nothing_about_the_spec(): void
    {
        $html = $this->page('description', ['__status' => 500, '__body' => ['detail' => 'boom']]);
        $this->assertStringNotContainsString('hasn’t released', $html, 'a broken call read as "no spec"');
        $this->assertStringNotContainsString(e(\App\Custom\TitleTabCounts::NO_SPEC), $html);
        $this->assertStringContainsString('title-viewer.wegov.nyc/no-menu/?code=70112', $html);
    }

    public function test_a_table_tab_leads_with_its_newest_fact(): void
    {
        $html = $this->page('candidates', self::profile());
        $this->assertStringContainsString('<p class="db-tab-lead">Newest: 31,309 names on its active list, in use until February 28, 2028.</p>', $html);
    }
}
