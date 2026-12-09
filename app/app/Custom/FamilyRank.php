<?php

namespace App\Custom;

/**
 * The order product families — and every other licence rollup: vendors, agencies,
 * kinds, functions, routes, data products — are RANKED in. ONE owner (2026-10-20).
 *
 * By what the City paid in the last full fiscal year (own contracts plus orders
 * under master agreements) once the payment scan has loaded, committed value
 * breaking ties; committed while it is cold (owner, 2026-09-30: the one
 * comparable number). A pie or a share takes its measure from `measure()`.
 *
 * ⚠ Why it has one owner: the Products table ranked by FY paid while the
 * Overview's "Largest product families" list took the api's committed order, so
 * Home named NICE first and left out Microsoft ($1.0B paid through master
 * agreements, $10.9M committed) and Oracle. Same split #844 fixed for the
 * Concentration strip, and the same split again on the Data page (INRIX "largest"),
 * the function pie (Office productivity absent), the family page's sellers (Dell
 * last) and the Agencies page (DOE last at $0). test_paid_ranking_owner.py keeps
 * every surface on this class.
 */
class FamilyRank
{
    /** True when a `money` block (a payload's summary money) carries FY paid. */
    public static function paidLoaded(array $money): bool
    {
        return !empty($money['last_fy']) && array_key_exists('paid_last_fy', $money) && $money['paid_last_fy'] !== null;
    }

    /** True when FY paid is loaded, so the ranking (and any figure shown beside it) is FY paid. */
    public static function paidRanked(array $lic): bool
    {
        return self::paidLoaded($lic['summary']['money'] ?? []);
    }

    /** The key a ranked list, a pie or a share is measured on. */
    public static function measure(bool $paid): string
    {
        return $paid ? 'paid_last_fy' : 'value';
    }

    /** Any list of licence rollup rows in ranking order. */
    public static function rank(array $rows, bool $paid): array
    {
        $rows = array_values($rows);
        if ($paid) {
            usort($rows, function ($a, $b) {
                return [(float) ($b['paid_last_fy'] ?? 0), (float) ($b['value'] ?? 0)]
                   <=> [(float) ($a['paid_last_fy'] ?? 0), (float) ($a['value'] ?? 0)];
            });
        } else {
            usort($rows, function ($a, $b) {
                return (float) ($b['value'] ?? 0) <=> (float) ($a['value'] ?? 0);
            });
        }
        return $rows;
    }

    /** The families in ranking order (the api's own order while payments are cold). */
    public static function ranked(array $lic): array
    {
        $fams = $lic['families'] ?? [];
        return self::paidRanked($lic) ? self::rank($fams, true) : $fams;
    }

    /** The figure a ranked list shows beside each row: what it is ranked by. */
    public static function figure(array $row, bool $paidRanked): float
    {
        return (float) ($paidRanked ? ($row['paid_last_fy'] ?? 0) : ($row['value'] ?? 0));
    }

    /** "in FY2026" / "committed": what a ranked list's figures are, for its note or header. */
    public static function basis(bool $paid, $fy): string
    {
        return $paid ? 'paid in FY' . $fy : 'committed';
    }
}
