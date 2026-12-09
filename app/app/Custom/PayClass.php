<?php

namespace App\Custom;

/**
 * The Civil List's PAY CLASS codes (column "PC" in the City's file): ONE owner of what each
 * letter means (Civil Service Reform T6, 2026-11-02).
 *
 * The City publishes no dictionary for these codes. This legend was contributed as an answer on
 * the Civil Service Reform site (question missing-specs), so every page that shows it carries
 * the Volunteer mark. It matches what the data shows on its own: the classes Databook already
 * treated as hourly or daily from the size of their rates (build_title_rollups.py: X, K, N, U,
 * P, W, E, O, L) are exactly the ones the legend calls Hourly or Day.
 *
 * Codes the Civil List carries that the legend does not name (the numeric ones, BW, WK) render
 * as the bare code, never a guess.
 */
class PayClass
{
    /** code => [full or part time, worker type, how the rate is stated] */
    const LEGEND = [
        'A' => ['Full-time', 'Civilian', 'Annual'],
        'B' => ['Full-time', 'Pedagogical', 'Annual'],
        'C' => ['Part-time', 'Civilian', 'Day'],
        'D' => ['Full-time', 'Uniform', 'Annual'],
        'E' => ['Full-time', 'Prevailing wage', 'Day'],
        'F' => ['Full-time', 'Uniform', 'Annual'],
        'G' => ['Part-time', 'Civilian', 'Prorated annual'],
        'H' => ['Full-time', 'Pedagogical', 'Annual'],
        'I' => ['Part-time', 'Civilian', 'Prorated annual'],
        'J' => ['Full-time', 'Seasonal', 'Annual'],
        'K' => ['Full-time', 'Prevailing wage', 'Day'],
        'L' => ['Part-time', 'Per diem', 'Hourly'],
        'M' => ['Part-time', 'Pedagogical', 'Day'],
        'N' => ['Part-time', 'Per diem', 'Hourly'],
        'O' => ['Full-time', 'Per diem', 'Hourly'],
        'P' => ['Part-time', 'Pedagogical', 'Day'],
        'Q' => ['Full-time', 'Prevailing wage', 'Day'],
        'R' => ['Full-time', 'Prevailing wage', 'Day'],
        'S' => ['Full-time', 'Civilian', 'Annual'],
        'T' => ['Full-time', 'Civilian', 'Annual'],
        'U' => ['Part-time', 'Seasonal', 'Hourly'],
        'V' => ['Part-time', 'Per diem', 'Hourly'],
        'W' => ['Full-time', 'Per diem', 'Hourly'],
        'X' => ['Part-time', 'Per diem', 'Hourly'],
        'Y' => ['Full-time', 'Pedagogical', 'Annual'],
        'Z' => ['Part-time', 'Per diem', 'Hourly'],
    ];

    /** The project site where the legend was contributed. */
    const SOURCE_PROJECT = 'civil-service-reform';

    /** "Full-time · Civilian · Annual rate", or null for a code the legend does not name. */
    public static function describe(?string $code): ?string
    {
        $row = self::LEGEND[strtoupper(trim((string) $code))] ?? null;
        return $row ? $row[0] . ' · ' . $row[1] . ' · ' . $row[2] . ' rate' : null;
    }

    /** Where the legend came from: the site's questions page. */
    public static function sourceHref(): string
    {
        return route('project-site.questions', ['project' => self::SOURCE_PROJECT]);
    }
}
