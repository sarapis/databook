<?php

namespace App\Custom;

/**
 * A person's contributions in counts, all time (re-review 2026-12-04, N8; Board 1's "14 published · 2 waiting for
 * review · 1 sent back"): ONE sentence for the Feed's rail and the Contributions page, from the api's one count
 * (modules/mydashboard.contribution_totals, served by /review/dashboard and /review/contributions/totals).
 * The words are the Contributions page's own badges: Published, Waiting for a reviewer, Not accepted, and what went
 * privately (a page report, a comment to the project team). null = unknown or none: say nothing, never "0".
 */
final class ContributionTotals
{
    /** The api's key => its words, in the order a line reads. */
    public const WORDS = ['live' => 'published', 'waiting' => 'waiting for review',
                          'not_accepted' => 'not accepted', 'private' => 'sent privately'];

    /** The parts of the line ("14 published", "2 waiting for review"), zeros left out; null when there is nothing. */
    public static function parts(mixed $totals): ?array
    {
        if (!is_array($totals) || !is_int($totals['total'] ?? null) || $totals['total'] < 1)
            return null;
        $parts = [];
        foreach (self::WORDS as $key => $words)
            if (is_int($totals[$key] ?? null) && $totals[$key] > 0)
                $parts[] = number_format($totals[$key]) . ' ' . $words;
        return $parts ?: null;
    }
}
