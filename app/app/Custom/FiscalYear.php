<?php

namespace App\Custom;

/**
 * NYC's fiscal year runs July 1 to June 30 and is named for the year it ends in:
 * FY2027 = July 2026 to June 2027.
 *
 * ⚠ The Spending dashboard and explorer defaulted to a literal 2026, so from July
 * 2026 the current year (on disk, refreshed daily) was never what a reader saw
 * first (found 2026-10-08). Checkbook itself opens on the current year.
 */
class FiscalYear
{
    public static function current(?\DateTimeInterface $now = null): int
    {
        $now = $now ?? new \DateTimeImmutable('now', new \DateTimeZone('America/New_York'));
        $y = (int) $now->format('Y');
        return (int) $now->format('n') >= 7 ? $y + 1 : $y;
    }
}
