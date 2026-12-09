<?php

namespace App\Custom;

/**
 * How the Products pages WORD money that may involve master agreements — ONE owner.
 *
 * ⚠⚠ THREE FIGURES, NEVER SUMMED (owner decision, 2026-09-29):
 * - **Paid**: Checkbook payments filed against the contracts' own ids. A FLOOR:
 *   purchases under a master agreement go on other orders and are not in it.
 * - **Committed**: what ordinary contracts obligate (`value` in every api payload).
 * - **Registered amount**: a master agreement's figure (`MA`/`MMA`,
 *   modules/contractkind): the amount registered for it. For a requirements contract
 *   (804 of 1,166 technology masters, 2026-10-18) it is an ESTIMATE of need, not a cap.
 *   It is neither spend nor money on top of committed, so it is stated beside
 *   committed, never added to it. Worded "ceiling" until #464, "authorized limit"
 *   until 2026-10-18 (owner): that name read as a cap most of these agreements lack.
 *
 * Rules, each once: a clause with nothing behind it is REMOVED, never "$0"; a
 * payload without the split keys yields nothing, never a blended fallback.
 */
class AuthorizedLimit
{
    const TERM = 'registered amount';

    // ⚠ The glossary's wording, never re-typed here (App\Custom\Glossary is its one owner).
    const DEFINITION = Glossary::TERMS['registered-amount']['short']
        . ' Purchases are made on separate orders, so it is neither money spent nor money on top of the committed figure.';

    // A product with no master agreement: nothing is filed elsewhere to trace.
    const PAID_NOTE = 'Payments recorded in Checkbook against these contracts.';

    // What the Paid COLUMN means, for every row (headers and method notes).
    const PAID_COLUMN_NOTE = 'Payments recorded in Checkbook: against each product\'s own contracts, plus the '
        . 'delivery orders placed under its master agreements, traced to each agreement through Checkbook\'s '
        . 'contract records. A warning icon marks a figure where some of those orders are not yet traced.';

    const MASTER_PAID_NOTE = 'Includes payments on the delivery orders placed under its master agreements, '
        . 'traced to each agreement through Checkbook\'s contract records.';

    const FY_UNTRACED_NOTE = 'Some master agreements are known only from Checkbook\'s own total so far: '
        . 'their orders are being traced to them, and until then their payments are missing from each year\'s figure.';

    const INCOMPLETE_NOTE = 'Some purchases under this product\'s master agreements are not yet traced, '
        . 'so this is less than was paid.';

    /**
     * One Paid cell: ['text', 'order', 'title', 'state', 'note', 'flag'].
     *
     * ⚠⚠ OWNER RULE (2026-09-30): ALWAYS SHOW PAID when there is a number, and flag it
     * when it is known or suspected to be incomplete. States:
     * - 'loading': the payment scan has not run ("…", never "$0");
     * - 'ok': complete, every master agreement traced and reconciled with Checkbook;
     * - 'partial': the amount, flagged, with what is missing in the tooltip. A payload
     *   without `paid_complete` (an older api) that holds a master is 'partial' too.
     */
    public static function paidCell(callable $fmt, array $a): array
    {
        if (!array_key_exists('paid', $a) || $a['paid'] === null) {
            return ['text' => '…', 'order' => -1, 'title' => 'Payments are still loading.',
                    'state' => 'loading', 'note' => null, 'flag' => false];
        }
        $masters  = (int) ($a['masters'] ?? 0);
        $complete = array_key_exists('paid_complete', $a) ? (bool) $a['paid_complete'] : $masters === 0;
        $via      = (float) ($a['paid_via_masters'] ?? 0);
        $title    = $masters > 0 ? self::MASTER_PAID_NOTE : self::PAID_NOTE;
        if ($complete) {
            // Agreements measured by traced orders, plus Checkbook-only ones whose own
            // Checkbook total stands in until their orders are traced (2026-09-30).
            $n = (int) ($a['masters_measured'] ?? $masters) + (int) ($a['masters_cb_total'] ?? 0);
            $note = $via > 0 ? 'incl. ' . $fmt($via) . ' through ' . $n . ' master ' . ($n === 1 ? 'agreement' : 'agreements') : null;
            if ($masters > 0) {
                $title .= ' Checkbook reports ' . $fmt((float) ($a['cb_master_spent'] ?? 0)) . ' spent through them.';
            }
            return ['text' => $fmt((float) $a['paid']), 'order' => (float) $a['paid'], 'title' => $title,
                    'state' => 'ok', 'note' => $note, 'flag' => false];
        }
        // ⚠ A Checkbook-only agreement settled by Checkbook's own total is not "not fully
        // traced" for all-years Paid (2026-10-01: the count read 286 of 348, 279 of them
        // settled that way); its by-year gap is spendsCell's to state.
        $untraced = $masters - (int) ($a['masters_measured'] ?? 0) - (int) ($a['masters_cb_total'] ?? 0);
        return ['text' => $fmt((float) $a['paid']), 'order' => (float) $a['paid'],
                'title' => implode(' ', self::incompleteBits($fmt, $a, true)),
                'state' => 'partial', 'flag' => true,
                'note' => 'incomplete: ' . $untraced . ' of ' . $masters . ' master '
                          . ($masters === 1 ? 'agreement' : 'agreements') . ' not fully traced'];
    }

    /**
     * Why a Paid figure is incomplete, sentence by sentence.
     *
     * ⚠⚠ A HOVER STATES MONEY FOR THE SAME WINDOW AS ITS FIGURE (audit 2026-10-20, P15):
     * the FY "City spends" cell carried paidCell's all-years title, "Includes $2.31B
     * through master agreements", under a one-year figure. `$allYears` false keeps
     * the counts and drops every all-years amount (orders paid through the masters,
     * Checkbook's untraced gap); the registered amount of an agreement missing from
     * Checkbook is not paid money in any window and stays.
     */
    private static function incompleteBits(callable $fmt, array $a, bool $allYears): array
    {
        $bits = [self::INCOMPLETE_NOTE];
        $np = (int) ($a['masters_partial'] ?? 0);
        if ($np > 0 && (float) ($a['paid_gap'] ?? 0) > 0) {
            $bits[] = $allYears
                ? 'About ' . $fmt((float) $a['paid_gap']) . ' that Checkbook reports under ' . $np . ' master '
                  . ($np === 1 ? 'agreement is' : 'agreements are') . ' not yet traced.'
                : 'Some orders under ' . $np . ' master ' . ($np === 1 ? 'agreement are' : 'agreements are')
                  . ' not yet traced.';
        }
        if ((int) ($a['masters_missing'] ?? 0) > 0) {
            $nm = (int) $a['masters_missing'];
            $bits[] = $nm . ' master ' . ($nm === 1 ? 'agreement is' : 'agreements are') . ' not in Checkbook\'s records'
                    . ((float) ($a['missing_limit'] ?? 0) > 0 ? ' (registered amount ' . $fmt((float) $a['missing_limit']) . ')' : '') . '.';
        }
        $via = (float) ($a['paid_via_masters'] ?? 0);
        if ($allYears && $via > 0) {
            $bits[] = 'Includes ' . $fmt($via) . ' through master agreements.';
        }
        return $bits;
    }

    /**
     * ⚠⚠ THE ONE COMPARABLE NUMBER (owner, 2026-09-30): what the City paid in the last
     * FULL fiscal year, both routes (a product's own contracts plus the orders under its
     * master agreements). One window for every product, so they compare: an all-years
     * Paid mixes own-contract payments from every lake year with orders traced only
     * since FY2016. Same shape as paidCell(), and the same incomplete flag.
     */
    public static function spendsCell(callable $fmt, array $a): array
    {
        $p = self::paidCell($fmt, $a);
        if (!array_key_exists('paid_last_fy', $a) || $a['paid_last_fy'] === null || empty($a['last_fy'])) {
            return ['text' => '…', 'order' => -1, 'title' => 'Payments are still loading.',
                    'state' => 'loading', 'note' => null, 'flag' => false];
        }
        // ⚠ Never paidCell's title: it states ALL-YEARS money under a one-year figure (P15).
        $title = self::spendsNote((int) $a['last_fy'])
               . ($p['flag'] ? ' ' . implode(' ', self::incompleteBits($fmt, $a, false)) : '');
        // ⚠ A year's figure needs each order traced to its agreement; a Checkbook-only
        // agreement's all-years total is known before that, its years are not
        // (owner, 2026-09-30: trace them night by night). Flag the year until then.
        $untraced = (int) ($a['masters_fy_untraced'] ?? 0);
        if ($untraced > 0 && !$p['flag']) {
            $m = (int) ($a['masters'] ?? 0);
            return ['text' => $fmt((float) $a['paid_last_fy']), 'order' => (float) $a['paid_last_fy'],
                    'title' => $title . ' ' . self::FY_UNTRACED_NOTE, 'state' => 'partial', 'flag' => true,
                    'note' => 'not yet traced by year: ' . $untraced . ' of ' . $m . ' master '
                              . ($m === 1 ? 'agreement' : 'agreements')];
        }
        if ($untraced > 0) {
            $title .= ' ' . self::FY_UNTRACED_NOTE;
        }
        $note = $p['flag'] ? $p['note'] : null;
        if ($note !== null && $untraced > 0) {
            $note .= '; ' . $untraced . ' not yet traced by year';
        }
        return ['text' => $fmt((float) $a['paid_last_fy']), 'order' => (float) $a['paid_last_fy'],
                'title' => $title, 'state' => $p['state'], 'flag' => $p['flag'], 'note' => $note];
    }

    /** "City spends, FY2026" — the label, wherever the number appears. */
    public static function spendsLabel($fy): string
    {
        return 'City spends' . ($fy ? ', FY' . (int) $fy : '');
    }

    /** What the number is, in one sentence. NYC's fiscal year runs July to June. */
    public static function spendsNote(int $fy): string
    {
        return 'Paid in Checkbook in City fiscal year ' . $fy . ' (July ' . ($fy - 1) . ' to June ' . $fy . '), '
            . 'on the product\'s own contracts plus the orders placed under its master agreements. '
            . 'The same year for every product, so they compare.';
    }

    /**
     * The yellow warning icon for a flagged cell, or ''. ⚠ OWNER RULE (2026-09-30): the
     * warning's words live in the icon's hover and are NOT printed again below the
     * figure. The icon itself is App\Custom\HelpIcon's (hover, focus and click).
     */
    public static function flagIcon(array $cell): string
    {
        if (empty($cell['flag'])) {
            return '';
        }
        $tip = trim((!empty($cell['note']) ? ucfirst($cell['note']) . '. ' : '') . ($cell['title'] ?? ''));
        return HelpIcon::warn($tip);
    }

    /** A cell's note to print under its figure: only when it carries no warning. */
    public static function plainNote(array $cell): ?string
    {
        return empty($cell['flag']) ? ($cell['note'] ?? null) : null;
    }

    /** "$634.7M registered amount on 5 master agreements", or null when there is none. */
    public static function limitText(callable $fmt, $limit, $masters): ?string
    {
        $masters = (int) $masters;
        $limit = (float) $limit;
        if ($masters <= 0 || $limit <= 0) {
            return null;
        }
        return $fmt($limit) . ' ' . self::TERM . ' on ' . $masters . ' master '
            . ($masters === 1 ? 'agreement' : 'agreements');
    }

    /** Paid, or null while the payment scan is still loading (NOT "$0"). */
    public static function paidText(callable $fmt, $paid): ?string
    {
        return $paid === null ? null : $fmt((float) $paid);
    }

    /** The expiring split: ['committed' => '$16.7M' | null, 'ceiling' => '… registered amount on …' | null]. */
    public static function parts(callable $fmt, array $s): array
    {
        if (!array_key_exists('expiring_committed', $s)) {
            return ['committed' => null, 'ceiling' => null];
        }
        return [
            'committed' => (int) ($s['expiring_contracts_committed'] ?? 0) > 0
                ? $fmt((float) $s['expiring_committed']) : null,
            'ceiling' => self::limitText($fmt, $s['expiring_ceiling'] ?? 0, $s['expiring_masters'] ?? 0),
        ];
    }

    /**
     * "$426.3M committed; separately, $117.6M registered amount on 5 master agreements", or ''.
     * ⚠ Never joined with "+" (audit P19): a plus sign between the two invites the one
     * sum this class exists to forbid — test_count_beside_money.py scans for it.
     */
    public static function phrase(callable $fmt, array $s): string
    {
        $p = self::parts($fmt, $s);
        return implode('; separately, ', array_filter([
            $p['committed'] !== null ? $p['committed'] . ' committed' : null,
            $p['ceiling'],
        ]));
    }
}
