<?php

namespace Tests\Unit;

use App\Custom\Money;
use PHPUnit\Framework\TestCase;

/**
 * The one short-money spelling (audit 2026-10-20, H11: "$974K" on Home, "$1.0M" on Data).
 */
class MoneyTest extends TestCase
{
    public function test_each_tier_and_its_decimals(): void
    {
        $this->assertSame('$974K', Money::short(974123), 'the H11 figure, on every page');
        $this->assertSame('$45.6M', Money::short(45.6e6));
        $this->assertSame('$2.31B', Money::short(2.31e9));
        $this->assertSame('$512', Money::short(512));
        $this->assertSame('$0', Money::short(0));
        $this->assertSame('$-1.5M', Money::short(-1.5e6), 'a negative keeps its tier');
    }

    public function test_a_value_that_rounds_up_takes_the_next_unit(): void
    {
        $this->assertSame('$1.0M', Money::short(999999));
        $this->assertSame('$1.00B', Money::short(999.96e6));
        $this->assertSame('$1K', Money::short(999.6));
    }

    public function test_an_absence_is_never_zero_dollars_when_the_page_says_so(): void
    {
        $this->assertSame('Not published', Money::short(null, 'Not published'));
        $this->assertSame('—', Money::short('', '—'));
        $this->assertSame('$0', Money::short(0, 'Not published'), 'a published zero is a zero');
    }
}
