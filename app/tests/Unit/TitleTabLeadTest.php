<?php

namespace Tests\Unit;

use App\Custom\TitleTabLead;
use PHPUnit\Framework\TestCase;

/**
 * Each title tab's first line (App\Custom\TitleTabLead), on figures from the rollup on
 * 2026-10-26: the newest fact, or what is missing and why; never a claim from a failed call.
 */
class TitleTabLeadTest extends TestCase
{
    /** Clerical Associate (10251), the fields the leads read. */
    private static function p(array $s = []): array
    {
        return ['available' => true, 'summary' => array_merge([
            'people' => 2763, 'salaried' => 2579, 'people_agencies' => 54, 'cl_year' => 2025,
            'positions' => 2249, 'positions_agencies' => 48, 'positions_mean' => 53666.02, 'ps_publication' => '2026-05-12',
            'open_postings' => 24, 'jobs_as_of' => '2026-10-26', 'postings_seen' => 0, 'last_posting_closed' => null, 'jobs_seen_since' => '2026-03-17',
            'lists' => 3, 'list_eligibles' => 3730, 'list_latest_expiry' => '2030-10-14',
            'provisionals' => 108, 'prov_date' => '2026-08-31'], $s)];
    }

    public function test_each_tab_leads_with_its_newest_fact(): void
    {
        $this->assertSame('Newest: 2,249 full-time positions in the May 12, 2026 Position Schedule, at 48 agencies, budgeted at $53,666 on average (budgeted, not pay received).',
            TitleTabLead::of('positions', self::p()));
        $this->assertSame('Newest: 24 postings open on NYC Jobs as published October 26, 2026.', TitleTabLead::of('jobs', self::p()));
        $this->assertSame('Newest: 2,763 people on the 2025 Civil List, at 54 agencies. 2,579 on a yearly rate, 184 on an hourly or daily one.',
            TitleTabLead::of('employees', self::p()));
        $this->assertSame('Newest: 3,730 names on 3 active lists, in use until October 14, 2030.', TitleTabLead::of('candidates', self::p()));
        $this->assertSame('Newest: 108 people serve provisionally in DCAS’s report of August 31, 2026, 3.9% of the 2025 Civil List count.',
            TitleTabLead::of('provisionals', self::p()));
    }

    public function test_an_empty_tab_says_what_is_missing(): void
    {
        $e = self::p(['positions' => null, 'open_postings' => null, 'people' => null, 'lists' => null, 'provisionals' => null]);
        $this->assertSame('The newest Position Schedule (May 12, 2026) budgets no position in this title.', TitleTabLead::of('positions', $e));
        $this->assertSame('No posting is open on NYC Jobs as published October 26, 2026. Databook has seen none since March 17, 2026.', TitleTabLead::of('jobs', $e));
        $this->assertSame('Nobody holds this title on the 2025 Civil List.', TitleTabLead::of('employees', $e));
        $this->assertSame('No active eligible list is on record for this title.', TitleTabLead::of('candidates', $e));
        $this->assertSame('No one serves provisionally in this title in DCAS’s newest report (August 31, 2026).', TitleTabLead::of('provisionals', $e));
    }

    public function test_with_nothing_open_the_jobs_tab_says_when_the_last_posting_closed(): void
    {
        $this->assertSame('No posting is open on NYC Jobs as published October 26, 2026. The last of the 4 Databook has seen since March 17, 2026 closed September 30, 2026.',
            TitleTabLead::of('jobs', self::p(['open_postings' => 0, 'postings_seen' => 4, 'last_posting_closed' => '2026-09-30'])));
    }

    public function test_a_share_over_the_civil_list_count_is_left_out(): void
    {
        // 0527A: 379 provisionals (Aug 2026) against 353 people (Civil List 2025).
        $this->assertSame('Newest: 379 people serve provisionally in DCAS’s report of August 31, 2026.',
            TitleTabLead::of('provisionals', self::p(['provisionals' => 379, 'people' => 353])));
    }

    public function test_everyone_on_an_hourly_rate_is_said_so(): void
    {
        // Monitor (12702): 11,466 people, none on a yearly rate.
        $this->assertSame('Newest: 11,466 people on the 2025 Civil List, at 1 agency. All are on an hourly or daily rate.',
            TitleTabLead::of('employees', self::p(['people' => 11466, 'salaried' => 0, 'people_agencies' => 1])));
    }

    public function test_the_exams_lead_names_the_next_exam_or_the_last_linked_window(): void
    {
        // Police Officer (70210): a window ahead on DCAS's schedule. The lead compares with
        // today, so these dates stay in the future (2026-11-02 made a fixed one fail).
        $this->assertSame('Next: the exam takes applications from November 2, 2099 until November 16, 2099.',
            TitleTabLead::of('exams', self::p(['next_exam_open' => '2099-11-02', 'next_exam_close' => '2099-11-16'])));
        // ...and once it has opened, only when it closes.
        $this->assertSame('Next: the exam takes applications until November 16, 2099.',
            TitleTabLead::of('exams', self::p(['next_exam_open' => '2026-01-05', 'next_exam_close' => '2099-11-16'])));
        // Sanitation Worker (70112)
        $this->assertSame('No new exam is scheduled. The last window linked to this title closed June 28, 2022.',
            TitleTabLead::of('exams', self::p(['next_exam_close' => null, 'last_exam_close' => '2022-06-28'])));
        // Community Assistant (56056), and 2,126 other titles never examined
        $this->assertSame('No exam window, eligible list or certification is on record for this title.',
            TitleTabLead::of('exams', self::p(['next_exam_close' => null, 'last_exam_close' => null, 'ever_examined' => false, 'lists' => null])));
        // Examined (a list, a certification) but no window linked: pre-2025 windows carry no title code.
        $this->assertSame('No new exam is scheduled, and no past window is linked to this title.',
            TitleTabLead::of('exams', self::p(['next_exam_close' => null, 'last_exam_close' => null, 'ever_examined' => true])));
    }

    public function test_no_summary_no_lead_and_only_table_tabs_have_one(): void
    {
        $this->assertNull(TitleTabLead::of('positions', false), 'a failed call claimed a fact');
        $this->assertNull(TitleTabLead::of('positions', ['detail' => 'boom']));
        $this->assertNull(TitleTabLead::of('overview', self::p()));
        $this->assertNull(TitleTabLead::of('description', self::p()));
    }
}
