<?php

namespace App\Custom;

/**
 * What an "Amount" cell can honestly say about one contract row. One owner for every
 * table that prints the cell.
 *
 * ⚠ A missing figure is never "$0". PASSPort has no award on record for a
 * contract whose base row is not in its file, and since #607 a contract with no
 * REGISTERED row has no committed value at all (its amendment's amount is pending,
 * not counted). The api sends `award_amount` / `current_amount` as null in those
 * cases and `value_recorded` false when neither exists; OTI's Digital tab showed 67
 * such rows as "$0" (2026-10-05).
 *
 * ⚠⚠ THE FIGURE IS THE MONEY RULE'S, current-else-award (`digitalscope.value_sql`),
 * the figure every total on the page sums. The cell printed `award_amount`, so 857
 * rows disagreed with the totals above them, net $903.9M (ATS: $367.2M shown,
 * $575.1M counted; audit C4, 2026-10-20). The original award is the note when it
 * differs.
 *
 * ⚠⚠ A MASTER AGREEMENT'S FIGURE IS A REGISTERED AMOUNT, never "Awarded" and never
 * committed money (modules/contractkind): CDW's $3.00B master read as awarded (audit
 * C3). It is labelled, and its sort key is -1 so a table ordering by amount never
 * interleaves it with committed rows.
 *
 * Returns [text, note, sort]: `note` is '' or a short qualifier for a second line;
 * `sort` is the number to order by (0 when nothing is recorded, -1 for a master).
 */
class ContractAmount
{
    const MASTER_NOTE = AuthorizedLimit::TERM . ', not spend';

    public static function isMaster(array $c): bool
    {
        if (array_key_exists('amount_kind', $c)) {
            return $c['amount_kind'] === 'ceiling';
        }
        return MasterAgreementPage::isMaster($c['contract_id'] ?? '');
    }

    public static function cell(array $c, callable $fmt): array
    {
        $award = $c['award_amount'] ?? null;
        $current = $c['current_amount'] ?? null;
        $figure = $current ?? $award;
        if (self::isMaster($c)) {
            return $figure === null
                ? ['Not registered', '', -1.0]
                : [$fmt((float) $figure), self::MASTER_NOTE, -1.0];
        }
        if ($figure === null) {
            return ['Not registered', '', 0.0];
        }
        if ($current === null) {
            return [$fmt((float) $award), '', (float) $award];
        }
        $note = $award === null ? 'no award on record'
            : (abs((float) $award - (float) $current) >= 0.5 ? 'awarded ' . $fmt((float) $award) : '');
        return [$fmt((float) $current), $note, (float) $current];
    }
}
