<?php

namespace App\Custom;

/**
 * How a page WRITES a short money figure ("$974K", "$1.5M", "$2.31B") — ONE owner.
 *
 * ⚠⚠ WHY (audit 2026-10-20, H11): twenty-odd views each typed their own `$fmtM`
 * closure, and they disagreed. The Data page's had no thousands tier, so one data
 * product read "$974K" in the Overview's Data band and "$1.0M" on the Data page it
 * links to; the capital pages printed billions to one decimal, the rest to two. A
 * view now names this formatter (`$fmtM = \App\Custom\Money::short(...);`) and
 * defines none of its own — test_one_money_formatter.py.
 */
class Money
{
    /**
     * $1.23B · $45.6M · $974K · $512. Two decimals for billions, one for millions,
     * none below. A value that ROUNDS up to the next unit takes it ("$1.0M", never
     * "$1,000K"). `$absent` is returned for null/blank/non-numeric when given, so a
     * page that means "not published" never prints "$0" for an absence.
     */
    public static function short($v, ?string $absent = null): string
    {
        if ($absent !== null && ($v === null || $v === '' || !is_numeric($v))) {
            return $absent;
        }
        $v = (float) $v;
        $a = abs($v);
        if ($a >= 1e9 || round($a / 1e6, 1) >= 1000) {
            return '$' . number_format($v / 1e9, 2) . 'B';
        }
        if ($a >= 1e6 || round($a / 1e3) >= 1000) {
            return '$' . number_format($v / 1e6, 1) . 'M';
        }
        if ($a >= 1e3 || round($a) >= 1000) {
            return '$' . number_format($v / 1e3, 0) . 'K';
        }
        return '$' . number_format($v, 0);
    }
}
