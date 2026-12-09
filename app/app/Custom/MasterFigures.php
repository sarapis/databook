<?php

namespace App\Custom;

/**
 * How old a master agreement's figures are, in words (audit M9, 2026-10-20). ONE owner of
 * the sentence, fed by the api's `as_of` (modules/masterfigures.as_of): Checkbook's
 * spent-to-date is re-checked per master on different days, and the order totals are summed
 * from the City payment records as of a date of their own. Every page printing either figure
 * prints this beside it (test_master_sources.py).
 */
class MasterFigures
{
    private static function day($iso): ?string
    {
        if (!is_string($iso) || !preg_match('/^\d{4}-\d{2}-\d{2}/', $iso)) {
            return null;
        }
        $d = DateText::date(substr($iso, 0, 10));
        return $d !== substr($iso, 0, 10) ? $d : null;
    }

    /** "Checkbook's figures checked between October 2, 2026 and October 18, 2026." or ''. */
    public static function checkbookAsOf($asOf): string
    {
        $a = self::day($asOf['checkbook_from'] ?? null);
        $b = self::day($asOf['checkbook_to'] ?? null);
        if (!$b) {
            return '';
        }
        return ($a && $a !== $b)
            ? "Checkbook NYC's figures as checked between {$a} and {$b}."
            : "Checkbook NYC's figures as checked on {$b}.";
    }

    /** "Payments through orders: City payment records as of October 15, 2026." or ''. */
    public static function ordersAsOf($asOf): string
    {
        $l = self::day($asOf['orders_lake'] ?? null);
        if (!$l) {
            return '';
        }
        $c = self::day($asOf['orders_computed'] ?? null);
        return "Payments through orders: City payment records as of {$l}"
            . ($c && $c !== $l ? ", summed {$c}." : '.');
    }

    /** Both sentences, for a table that shows both figures. */
    public static function asOf($asOf): string
    {
        return trim(self::checkbookAsOf($asOf) . ' ' . self::ordersAsOf($asOf));
    }
}
