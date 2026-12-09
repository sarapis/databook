<?php

namespace App\Custom;

/**
 * The ONE owner of an Opportunities entry's URL (docs/OPPORTUNITIES-PLAN.md §4.1), as
 * MasterAgreementPage is for a master agreement: /sites/digital-services/opportunities/
 * {kind}/{id}, kind `renewal` (id = contract id) or `upcoming` (id = EPIN).
 */
class OpportunityPage
{
    public const KINDS = ['renewal', 'upcoming'];
    public const ID = '[A-Za-z0-9][A-Za-z0-9\-_.]{2,63}';

    public static function valid(string $kind, string $id): bool
    {
        return in_array($kind, self::KINDS, true) && preg_match('/^' . self::ID . '$/', $id) === 1;
    }

    public static function href(string $kind, string $id): string
    {
        return route('research.digital-reform.opportunity', ['kind' => $kind, 'id' => $id]);
    }

    /**
     * A contract's link from the list or an entry (owner, 2026-10-21): the WORKSPACE
     * dossier (the Opportunities task's entry) for a signed-in person, the PUBLIC contract
     * page for anyone else. ⚠ A signed-out reader never gets a /review URL. A contract no
     * longer in the renewal queue has no dossier: the public page, for everyone.
     */
    public static function contractHref(string $contractId, bool $signedIn, bool $inQueue = true): string
    {
        return $signedIn && $inQueue
            ? route('review.opportunity', ['kind' => 'renewal', 'id' => $contractId])
            : route('procurement.contract', ['id' => $contractId]);
    }

    /**
     * "Add an alternative": where a person suggests an open-source alternative for this
     * entry's product line or publisher, the "Add to this entry" form's suggestion part
     * (#944). Signed out, it goes through sign-in and lands back there (the app's
     * `return`, as /review routes do). Null when identity is off (no one to credit, so
     * the form does not exist).
     */
    public static function addAlternativeHref(string $kind, string $id, bool $signedIn): ?string
    {
        if (!config('identity.enabled')) {
            return null;
        }
        $form = route('research.digital-reform.opportunity.add', ['kind' => $kind, 'id' => $id], false) . '#add-suggest';
        return $signedIn ? url($form) : route('identity.signin', ['return' => $form]);
    }

    /**
     * Why a filter combination matches nothing (owner, 2026-10-21), from the api's
     * `relaxed` counts: [sentence, [[label, count, url-overrides], ...]], e.g. "No
     * solicitation has its decision in 6 to 12 months." and, for each filter that is on,
     * how many entries match without it. `$f` is the page's filters, `$agencies` the
     * api's options.
     */
    public static function emptyNote(array $f, array $relaxed, array $agencies = []): array
    {
        $noun = ['renewal' => 'contract up for renewal', 'upcoming' => 'solicitation'][$f['kind'] ?? ''] ?? 'entry';
        $agency = '';
        foreach ($agencies as $a) {
            if ((int) ($a['org_id'] ?? 0) === (int) ($f['org'] ?? -1)) $agency = (string) ($a['name'] ?? '');
        }
        $when = ['ahead' => 'has a decision date ahead', 'planning' => 'has its decision in 6 to 12 months',
                 'overdue' => 'is overdue'][$f['when'] ?? 'ahead'] ?? null;
        $clauses = array_values(array_filter([
            $when,
            !empty($f['within']) ? 'has its decision within ' . $f['within'] . ' months' : null,
            !empty($f['org']) ? 'is at ' . ($agency ?: 'this agency') : null,
            !empty($f['purchase']) ? 'is classed ' . PurchaseClass::label($f['purchase']) : null,
            !empty($f['value_min']) ? 'is worth ' . Money::short((float) $f['value_min']) . ' or more' : null,
            !empty($f['oss']) ? 'has an open-source alternative' : null,
            !empty($f['build_ai']) ? 'is assessed as an AI-coding opportunity' : null,
        ]));
        $last = array_pop($clauses);
        $sentence = 'No ' . $noun . ' ' . ($clauses ? implode(', ', $clauses) . ' and ' . $last : $last) . '.';
        // api parameter -> [the page's label for taking it off, the page filters that drop]
        $off = [
            'kind' => ['Type: both', ['kind' => null]],
            'when' => ['Decision: any date', ['when' => 'any', 'within' => null]],
            'months_max' => ['Without the "within" limit', ['within' => null]],
            'org_id' => ['Every agency', ['org' => null]],
            'purchase_kind' => ['Any kind of purchase', ['purchase' => null]],
            'value_min' => ['Any value', ['value_min' => null]],
            'has_oss' => ['With or without an open-source alternative', ['oss' => null]],
            'ai_coding' => ['With or without an AI-coding assessment', ['build_ai' => null]],
        ];
        $ways = [];
        foreach ($relaxed as $param => $n) {
            if (isset($off[$param]) && (int) $n > 0) {
                $ways[] = [$off[$param][0], (int) $n, $off[$param][1]];
            }
        }
        return [$sentence, $ways];
    }

    /** The decision line: "June 30, 2027 (8.3 months; contract end date)", or the basis alone. */
    public static function decision(array $d): string
    {
        $basis = (string) ($d['basis'] ?? '');
        if (empty($d['date'])) {
            return $basis !== '' ? ucfirst($basis) : 'Not recorded';
        }
        $m = $d['months_away'] ?? null;
        $when = DateText::date($d['date']);
        $away = $m === null ? '' : ($m < 0 ? 'passed' : ($m < 1 ? 'within a month' : number_format((float) $m, 1) . ' months'));
        return $when . ' (' . trim($away . ($away !== '' && $basis !== '' ? '; ' : '') . $basis) . ')';
    }

    /** The value as the api serves it: committed, a registered amount (labelled), or none. */
    public static function value(array $v): string
    {
        if (($v['amount'] ?? null) === null) {
            return 'No estimate published';
        }
        $m = Money::short((float) $v['amount']);
        return ($v['kind'] ?? '') === 'registered' ? $m . ' registered amount (master agreement)' : $m . ' committed';
    }

    /** The rating's parts as an entry page lists them (modules/opportunities.rating's breakdown keys).
     *  A part that rests on an AI or Reviewed value carries that `provenance`; the page marks it. */
    public const RATING_PARTS = ['open_source' => 'Open source', 'ai_coding' => 'AI coding', 'size' => 'Size'];

    /** The 1-10 rating as the list shows it: "7 / 10", or "—" when there is none (no opportunity). */
    public static function rating($r): string
    {
        return $r === null ? '—' : ((int) $r) . ' / 10';
    }

    /** A rating part's points without trailing zeros: 3.5, 1.75, 2. */
    public static function points($p): string
    {
        return rtrim(rtrim(number_format((float) $p, 2, '.', ''), '0'), '.');
    }

    /** "AutoCAD (Autodesk)", "Autodesk (product line unknown)", or why there is none. */
    public static function product(array $p): string
    {
        return match ($p['status'] ?? 'none') {
            'line' => ($p['product_line'] ?? '') . (($p['publisher'] ?? '') !== ($p['product_line'] ?? '') ? ' (' . $p['publisher'] . ')' : ''),
            'publisher_only' => ($p['publisher'] ?? '') . ' (product line unknown)',
            'unknown' => ($p['product'] ?? '') . ' (not matched to a known product)',
            default => 'Not a licensed product',
        };
    }
}
