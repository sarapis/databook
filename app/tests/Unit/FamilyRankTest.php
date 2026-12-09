<?php

namespace Tests\Unit;

use App\Custom\FamilyRank;
use PHPUnit\Framework\TestCase;

class FamilyRankTest extends TestCase
{
    private function lic(?float $fyPaid): array
    {
        // The api's own order is committed: NICE first, Microsoft (masters) far below.
        return [
            'summary' => ['money' => ['last_fy' => 2026, 'paid_last_fy' => $fyPaid]],
            'families' => [
                ['key' => 'NICE', 'value' => 170.2e6, 'paid_last_fy' => 30.0e6],
                ['key' => 'Axon', 'value' => 112.5e6, 'paid_last_fy' => 20.0e6],
                ['key' => 'Microsoft', 'value' => 10.9e6, 'paid_last_fy' => 395.0e6],
                ['key' => 'Oracle', 'value' => 0.0, 'paid_last_fy' => 40.0e6],
            ],
        ];
    }

    public function test_once_payments_load_the_families_rank_by_fy_paid(): void
    {
        $lic = $this->lic(755.5e6);
        $this->assertTrue(FamilyRank::paidRanked($lic));
        $keys = array_column(FamilyRank::ranked($lic), 'key');
        $this->assertSame(['Microsoft', 'Oracle', 'NICE', 'Axon'], $keys);
        $this->assertSame(395.0e6, FamilyRank::figure(FamilyRank::ranked($lic)[0], true));
    }

    public function test_while_payments_are_cold_the_api_order_and_committed_stand(): void
    {
        $lic = $this->lic(null);
        $this->assertFalse(FamilyRank::paidRanked($lic));
        $this->assertSame(['NICE', 'Axon', 'Microsoft', 'Oracle'], array_column(FamilyRank::ranked($lic), 'key'));
        $this->assertSame(170.2e6, FamilyRank::figure(FamilyRank::ranked($lic)[0], false));
    }

    public function test_any_rollup_ranks_and_measures_through_the_owner(): void
    {
        // Licences by vendor, 2026-10-20: Dell (the Microsoft reseller) was 17th by committed.
        $vendors = [
            ['key' => 'SHI', 'value' => 60.0e6, 'paid_last_fy' => 25.0e6],
            ['key' => 'DELL MARKETING LP', 'value' => 19.9e6, 'paid_last_fy' => 381.1e6],
            ['key' => 'NICE', 'value' => 80.0e6, 'paid_last_fy' => 12.0e6],
        ];
        $this->assertSame(['DELL MARKETING LP', 'SHI', 'NICE'], array_column(FamilyRank::rank($vendors, true), 'key'));
        $this->assertSame(['NICE', 'SHI', 'DELL MARKETING LP'], array_column(FamilyRank::rank($vendors, false), 'key'));
        $this->assertSame('paid_last_fy', FamilyRank::measure(true));
        $this->assertSame('value', FamilyRank::measure(false));
        $this->assertSame('paid in FY2026', FamilyRank::basis(true, 2026));
        $this->assertSame('committed', FamilyRank::basis(false, 2026));
        $this->assertTrue(FamilyRank::paidLoaded(['last_fy' => 2026, 'paid_last_fy' => 0.0]));
        $this->assertFalse(FamilyRank::paidLoaded(['last_fy' => 2026, 'paid_last_fy' => null]));
    }

    public function test_a_payload_without_money_never_claims_to_be_paid_ranked(): void
    {
        $this->assertFalse(FamilyRank::paidRanked(['families' => []]));
        $this->assertSame([], FamilyRank::ranked([]));
    }
}
