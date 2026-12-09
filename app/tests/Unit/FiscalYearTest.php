<?php

namespace Tests\Unit;

use App\Custom\FiscalYear;
use PHPUnit\Framework\TestCase;

class FiscalYearTest extends TestCase
{
    public function test_the_fiscal_year_turns_on_july_first_in_new_york(): void
    {
        $ny = new \DateTimeZone('America/New_York');
        $this->assertSame(2026, FiscalYear::current(new \DateTimeImmutable('2026-06-30 23:59', $ny)));
        $this->assertSame(2027, FiscalYear::current(new \DateTimeImmutable('2026-07-01 00:00', $ny)));
        $this->assertSame(2027, FiscalYear::current(new \DateTimeImmutable('2026-10-08 12:00', $ny)));
        $this->assertSame(2027, FiscalYear::current(new \DateTimeImmutable('2027-01-15', $ny)));
    }
}
