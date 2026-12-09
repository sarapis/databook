<?php

namespace Tests\Unit;

use App\Http\Controllers\ProcurementController;
use PHPUnit\Framework\TestCase;

/**
 * A share's numerator and denominator come from the SAME unfolded set (audit
 * 2026-10-20, H12): the Data band said "55% carries no identified kind" because the
 * share was summed from the pie AFTER its top-5 fold, where "Not yet tagged" (ranked
 * past fifth) was already inside "N others". The true share was 57%.
 */
class SliceSharesTest extends TestCase
{
    private function slices(array $rows, array $grey): array
    {
        $m = new \ReflectionMethod(ProcurementController::class, '_slices');
        return $m->invoke(null, $rows, 'label', 'value', $grey, '');
    }

    public function test_an_abstention_folded_into_others_still_counts_in_its_share(): void
    {
        $rows = [
            ['label' => 'Function not identified', 'value' => 55.0],
            ['label' => 'Maps', 'value' => 10.0], ['label' => 'Legal', 'value' => 9.0],
            ['label' => 'Traffic', 'value' => 8.0], ['label' => 'Credit', 'value' => 7.0],
            ['label' => 'Health', 'value' => 6.0],
            ['label' => 'Not yet tagged', 'value' => 2.0],   // ranks 7th: folded
            ['label' => 'Weather', 'value' => 3.0],
        ];
        $s = $this->slices($rows, ['Function not identified', 'Not yet tagged']);
        $this->assertNotContains('Not yet tagged', $s['labels'], 'the fixture must fold it, or the test proves nothing');
        $this->assertEqualsWithDelta(100.0, $s['total'], 1e-9);
        $this->assertEqualsWithDelta(57.0, $s['grey_value'], 1e-9);
        $this->assertEqualsWithDelta(57.0, $s['grey_share'], 1e-9, 'numerator and denominator over the same unfolded rows');
    }

    public function test_no_abstention_is_a_zero_share_and_an_empty_list_divides_by_nothing(): void
    {
        $this->assertSame(0.0, $this->slices([['label' => 'Maps', 'value' => 4.0]], ['Not yet tagged'])['grey_share']);
        $this->assertSame(0.0, $this->slices([], ['Not yet tagged'])['grey_share']);
    }
}
