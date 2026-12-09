<?php

namespace App\Custom;

/**
 * A count printed beside committed money, from the SAME set: one owner.
 *
 * ⚠⚠ Audit H7 (2026-10-20): Home read "1,240 ($2.68B) expire before 2030". $2.68B is
 * the committed money of 1,169 ordinary contracts; the 1,240 also counted 71 master
 * agreements, whose figure is a registered amount and is not in the $2.68B. A reader
 * divides one by the other. The Renewal Queue summary serves both halves
 * (`committed_count` / `committed_value`, `ceiling_count` / `ceiling_value`), and this
 * reads them as pairs, so a sentence cannot take its count from one set and its money
 * from another. test_count_beside_money.py fails a view that pairs `['count']` with a
 * committed figure.
 */
class CommittedCount
{
    /**
     * ['count' => committed contracts, 'committed' => their money, 'masters' => master
     * agreements, 'registered' => their registered amount], or null when the payload has
     * no split (never a blended fallback) or the set is empty.
     */
    public static function split(array $summary): ?array
    {
        if (!array_key_exists('committed_count', $summary) || !array_key_exists('committed_value', $summary)) {
            return null;
        }
        $out = [
            'count'      => (int) $summary['committed_count'],
            'committed'  => (float) $summary['committed_value'],
            'masters'    => (int) ($summary['ceiling_count'] ?? 0),
            'registered' => (float) ($summary['ceiling_value'] ?? 0),
        ];
        return ($out['count'] + $out['masters']) > 0 ? $out : null;
    }
}
