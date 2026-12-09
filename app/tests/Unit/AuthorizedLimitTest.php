<?php

namespace Tests\Unit;

use App\Custom\AuthorizedLimit;
use PHPUnit\Framework\TestCase;

/**
 * The wording owner for money involving master agreements. Figures are prod's, 2026-09-29.
 */
class AuthorizedLimitTest extends TestCase
{
    private function fmt(): callable
    {
        return function ($v) { return '$' . number_format($v / 1000000, 1) . 'M'; };
    }

    public function test_committed_and_the_limit_are_stated_apart(): void
    {
        $s = ['expiring_value' => 543.9e6, 'expiring_committed' => 426.3e6,
              'expiring_contracts_committed' => 208, 'expiring_ceiling' => 117.6e6, 'expiring_masters' => 5];
        $this->assertSame('$426.3M committed; separately, $117.6M registered amount on 5 master agreements',
                          AuthorizedLimit::phrase($this->fmt(), $s));
    }

    public function test_a_lone_master_reads_as_a_limit_never_zero_committed(): void
    {
        $s = ['expiring_committed' => 0.0, 'expiring_contracts_committed' => 0,
              'expiring_ceiling' => 57.0e6, 'expiring_masters' => 1];
        $this->assertSame('$57.0M registered amount on 1 master agreement', AuthorizedLimit::phrase($this->fmt(), $s));
        $this->assertNull(AuthorizedLimit::parts($this->fmt(), $s)['committed']);
    }

    public function test_no_masters_means_no_limit_clause(): void
    {
        $s = ['expiring_committed' => 0.2e6, 'expiring_contracts_committed' => 3,
              'expiring_ceiling' => 0.0, 'expiring_masters' => 0];
        $this->assertSame('$0.2M committed', AuthorizedLimit::phrase($this->fmt(), $s));
        $this->assertNull(AuthorizedLimit::limitText($this->fmt(), 0, 0));
    }

    public function test_a_payload_without_the_split_never_falls_back_to_the_blended_sum(): void
    {
        $this->assertSame('', AuthorizedLimit::phrase($this->fmt(), ['expiring_value' => 543.9e6, 'expiring' => 213]));
    }

    public function test_paid_that_has_not_loaded_is_not_zero(): void
    {
        $this->assertNull(AuthorizedLimit::paidText($this->fmt(), null));
        $this->assertSame('$0.0M', AuthorizedLimit::paidText($this->fmt(), 0));
    }

    public function test_the_word_ceiling_is_gone_from_what_a_reader_sees(): void
    {
        $this->assertStringNotContainsStringIgnoringCase('ceiling', AuthorizedLimit::DEFINITION);
        $this->assertStringNotContainsStringIgnoringCase('ceiling',
            (string) AuthorizedLimit::limitText($this->fmt(), 634.7e6, 5));
    }

    public function test_an_incomplete_paid_is_shown_and_flagged(): void
    {
        // Prod 2026-09-30: Microsoft traced $869.3M through 4 masters; a fifth ($4K limit)
        // is not in Checkbook. Owner rule: show the number, flag it.
        $ms = ['masters' => 5, 'masters_measured' => 4, 'masters_partial' => 0, 'masters_missing' => 1,
               'missing_limit' => 4000.0, 'paid_complete' => false, 'paid' => 879.2e6,
               'paid_via_masters' => 869.3e6, 'paid_gap' => 0.0, 'cb_master_spent' => 874.3e6];
        $cell = AuthorizedLimit::paidCell($this->fmt(), $ms);
        $this->assertSame('partial', $cell['state']);
        $this->assertTrue($cell['flag']);
        $this->assertSame('$879.2M', $cell['text']);
        $this->assertSame('incomplete: 1 of 5 master agreements not fully traced', $cell['note']);
        $this->assertStringContainsString("not in Checkbook's records", $cell['title']);
        // an older payload without the flag that holds a master is flagged, never plain
        $this->assertTrue(AuthorizedLimit::paidCell($this->fmt(), ['masters' => 5, 'paid' => 10.7e6])['flag']);
        $this->assertSame('loading', AuthorizedLimit::paidCell($this->fmt(), ['masters' => 0, 'paid' => null])['state']);
    }

    public function test_a_complete_paid_says_how_much_came_through_master_agreements(): void
    {
        $ms = ['masters' => 4, 'masters_measured' => 4, 'paid_complete' => true, 'paid' => 42.7e6,
               'paid_via_masters' => 41.2e6, 'cb_master_spent' => 43.6e6];
        $cell = AuthorizedLimit::paidCell($this->fmt(), $ms);
        $this->assertSame('ok', $cell['state']);
        $this->assertFalse($cell['flag']);
        $this->assertSame('incl. $41.2M through 4 master agreements', $cell['note']);
        $this->assertStringContainsString('Checkbook reports $43.6M', $cell['title']);
        $this->assertSame('$64.3M', AuthorizedLimit::paidCell($this->fmt(), ['masters' => 0, 'paid' => 64.3e6])['text']);
    }

    public function test_the_paid_wording_does_not_say_masters_are_excluded(): void
    {
        // Since the order -> master tracing (2026-09-30) master purchases ARE counted;
        // the old note ("…are filed under other orders and are not included") was wrong.
        $this->assertStringNotContainsString('not included', AuthorizedLimit::PAID_NOTE);
        $this->assertStringNotContainsString('not included', AuthorizedLimit::PAID_COLUMN_NOTE);
        $this->assertStringContainsString('traced', AuthorizedLimit::PAID_COLUMN_NOTE);
        $this->assertSame('Payments recorded in Checkbook against these contracts.',
            AuthorizedLimit::paidCell(function ($v) { return '$' . $v; }, ['masters' => 0, 'paid' => 5.0])['title']);
    }

    // ⚠ The one comparable number (owner, 2026-09-30). Figures are prod's, FY2026.
    public function test_city_spends_is_the_last_fiscal_year_not_all_years(): void
    {
        $a = ['paid' => 64.3e6, 'paid_last_fy' => 22.2e6, 'last_fy' => 2026, 'masters' => 0];
        $c = AuthorizedLimit::spendsCell($this->fmt(), $a);
        $this->assertSame('$22.2M', $c['text']);
        $this->assertSame(22.2e6, $c['order']);
        $this->assertFalse($c['flag']);
        $this->assertStringContainsString('July 2025 to June 2026', $c['title']);
        $this->assertSame('City spends, FY2026', AuthorizedLimit::spendsLabel(2026));
    }

    public function test_city_spends_carries_the_same_incomplete_flag_as_paid(): void
    {
        $a = ['paid' => 880.9e6, 'paid_last_fy' => 384.2e6, 'last_fy' => 2026, 'masters' => 5,
              'paid_complete' => false, 'masters_measured' => 4, 'masters_missing' => 1, 'paid_via_masters' => 870.2e6];
        $c = AuthorizedLimit::spendsCell($this->fmt(), $a);
        $this->assertSame('$384.2M', $c['text']);
        $this->assertTrue($c['flag']);
        $this->assertSame(AuthorizedLimit::paidCell($this->fmt(), $a)['note'], $c['note']);
    }

    // Audit 2026-10-20 (P15): the FY figure's hover said "Includes $2.31B through master
    // agreements", an ALL-YEARS amount. A hover states money for its figure's window only.
    public function test_the_fy_hover_never_carries_an_all_years_amount(): void
    {
        $a = ['paid' => 3117.2e6, 'paid_last_fy' => 600.6e6, 'last_fy' => 2026, 'masters' => 348,
              'paid_complete' => false, 'masters_measured' => 62, 'masters_cb_total' => 279,
              'masters_partial' => 5, 'paid_gap' => 41.0e6, 'masters_missing' => 2, 'missing_limit' => 0.2e6,
              'paid_via_masters' => 2310.7e6];
        $paid = AuthorizedLimit::paidCell($this->fmt(), $a)['title'];
        $this->assertStringContainsString('Includes $2,310.7M through master agreements.', $paid, 'all-years Paid keeps it');
        $this->assertStringContainsString('About $41.0M that Checkbook reports', $paid);
        $fy = AuthorizedLimit::spendsCell($this->fmt(), $a);
        $this->assertTrue($fy['flag'], 'still flagged incomplete');
        $this->assertStringNotContainsString('$2,310.7M', $fy['title']);
        $this->assertStringNotContainsString('$41.0M', $fy['title']);
        $this->assertStringNotContainsString('Includes', $fy['title']);
        $this->assertStringContainsString('Some orders under 5 master agreements are not yet traced.', $fy['title']);
        $this->assertStringContainsString('2 master agreements are not in Checkbook', $fy['title']);
    }

    public function test_city_spends_that_has_not_loaded_is_not_zero(): void
    {
        foreach ([['paid' => null], ['paid' => 1.0, 'paid_last_fy' => null, 'last_fy' => 2026],
                  ['paid' => 1.0, 'paid_last_fy' => 0.0, 'last_fy' => null]] as $a) {
            $c = AuthorizedLimit::spendsCell($this->fmt(), $a);
            $this->assertSame('…', $c['text']);
            $this->assertSame('loading', $c['state']);
        }
        $zero = AuthorizedLimit::spendsCell($this->fmt(), ['paid' => 72.4e6, 'paid_last_fy' => 0.0, 'last_fy' => 2026]);
        $this->assertSame('$0.0M', $zero['text'], 'a product nobody paid for this year reads $0, not loading');
    }

    // ⚠ Owner rule, 2026-09-30: a warning's words are in the icon's hover, not printed below.
    public function test_a_warning_carries_its_words_in_the_hover_and_nowhere_else(): void
    {
        $a = ['paid' => 880.9e6, 'paid_last_fy' => 384.2e6, 'last_fy' => 2026, 'masters' => 5,
              'paid_complete' => false, 'masters_measured' => 4, 'masters_missing' => 1, 'paid_via_masters' => 870.2e6];
        $c = AuthorizedLimit::spendsCell($this->fmt(), $a);
        $icon = AuthorizedLimit::flagIcon($c);
        $this->assertStringContainsString('text-warning', $icon);
        $this->assertStringContainsString('data-bs-content="Incomplete: 1 of 5 master agreements not fully traced. ', $icon);
        $this->assertNull(AuthorizedLimit::plainNote($c), 'a flagged cell prints no note below its figure');
        $ok = AuthorizedLimit::paidCell($this->fmt(), ['paid' => 45.4e6, 'masters' => 4, 'paid_complete' => true,
                                                         'masters_measured' => 4, 'paid_via_masters' => 42.8e6]);
        $this->assertSame('', AuthorizedLimit::flagIcon($ok));
        $this->assertSame('incl. $42.8M through 4 master agreements', AuthorizedLimit::plainNote($ok));
        $this->assertStringNotContainsString('"<', AuthorizedLimit::flagIcon(['flag' => true, 'note' => 'a "quoted" <b>', 'title' => '']));
    }

    // Owner, 2026-09-30 (option 1): a Checkbook-only master's years are flagged until traced.
    public function test_city_spends_is_flagged_while_masters_are_untraced_by_year(): void
    {
        $a = ['paid' => 995.5e6, 'paid_last_fy' => 394.8e6, 'last_fy' => 2026, 'masters' => 11,
              'paid_complete' => true, 'masters_measured' => 5, 'masters_cb_total' => 6,
              'masters_fy_untraced' => 6, 'paid_via_masters' => 984.8e6];
        $c = AuthorizedLimit::spendsCell($this->fmt(), $a);
        $this->assertTrue($c['flag']);
        $this->assertSame('not yet traced by year: 6 of 11 master agreements', $c['note']);
        $this->assertFalse(AuthorizedLimit::paidCell($this->fmt(), $a)['flag'], 'all-years Paid is complete');
        $this->assertSame('incl. $984.8M through 11 master agreements', AuthorizedLimit::paidCell($this->fmt(), $a)['note']);
    }

    // 2026-10-01: Products read "286 of 348 not fully traced"; 279 were settled by Checkbook's totals.
    public function test_agreements_settled_by_checkbooks_total_are_not_counted_as_not_fully_traced(): void
    {
        $a = ['paid' => 3117.2e6, 'paid_last_fy' => 600.6e6, 'last_fy' => 2026, 'masters' => 348,
              'paid_complete' => false, 'masters_measured' => 62, 'masters_cb_total' => 279,
              'masters_partial' => 5, 'masters_missing' => 2, 'masters_fy_untraced' => 279, 'paid_via_masters' => 2210.7e6];
        $this->assertSame('incomplete: 7 of 348 master agreements not fully traced', AuthorizedLimit::paidCell($this->fmt(), $a)['note']);
        $this->assertSame('incomplete: 7 of 348 master agreements not fully traced; 279 not yet traced by year',
                          AuthorizedLimit::spendsCell($this->fmt(), $a)['note']);
    }
}
