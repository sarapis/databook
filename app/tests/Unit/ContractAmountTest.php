<?php

namespace Tests\Unit;

use App\Custom\CommittedCount;
use App\Custom\ContractAmount;
use PHPUnit\Framework\TestCase;

/**
 * The Amount cell and the count-beside-money pair. Figures are prod's, 2026-10-20 (audit C3/C4/H7).
 */
class ContractAmountTest extends TestCase
{
    private function fmt(): callable
    {
        return function ($v) { return '$' . number_format($v / 1000000, 1) . 'M'; };
    }

    public function test_an_ordinary_contract_shows_committed_money_with_the_award_as_its_note(): void
    {
        // ATS: the list printed the award ($367.2M) while the totals counted $575.1M.
        [$t, $n, $s] = ContractAmount::cell(['contract_id' => 'CT1-858-1', 'amount_kind' => 'committed',
                                             'award_amount' => 367.2e6, 'current_amount' => 575.1e6], $this->fmt());
        $this->assertSame(['$575.1M', 'awarded $367.2M', 575.1e6], [$t, $n, $s]);
    }

    public function test_a_master_is_a_registered_amount_and_never_sorts_among_committed_rows(): void
    {
        [$t, $n, $s] = ContractAmount::cell(['contract_id' => 'MA1-858-20268807651', 'amount_kind' => 'ceiling',
                                             'award_amount' => 3.0e9, 'current_amount' => null], $this->fmt());
        $this->assertSame('$3,000.0M', $t);
        $this->assertSame('registered amount, not spend', $n);
        $this->assertSame(-1.0, $s);
        // Without amount_kind, the id decides (MMA too).
        $this->assertTrue(ContractAmount::isMaster(['contract_id' => 'MMA1-858-20268803269']));
        $this->assertFalse(ContractAmount::isMaster(['contract_id' => 'CTA1-858-1']));
    }

    public function test_nothing_recorded_is_never_zero(): void
    {
        $this->assertSame(['Not registered', '', 0.0],
                          ContractAmount::cell(['award_amount' => null, 'current_amount' => null], $this->fmt()));
        $this->assertSame(['$0.4M', 'no award on record', 439767.25],
                          ContractAmount::cell(['award_amount' => null, 'current_amount' => 439767.25], $this->fmt()));
    }

    public function test_the_count_beside_committed_money_is_the_committed_set(): void
    {
        $s = CommittedCount::split(['count' => 1240, 'committed_count' => 1169, 'committed_value' => 2.68e9,
                                    'ceiling_count' => 71, 'ceiling_value' => 1.6e9]);
        $this->assertSame(1169, $s['count']);
        $this->assertSame(71, $s['masters']);
        // No split served: nothing, never the blended count.
        $this->assertNull(CommittedCount::split(['count' => 1240, 'total_value' => 4.3e9]));
    }
}
