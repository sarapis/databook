<?php

namespace App\Custom;

/**
 * The count on each of a title page's tabs (sub/titleheader), so a reader sees what a tab
 * holds before opening it: each is the rollup's own figure (build_title_rollups, the one
 * owner of title figures; /get/titles/{id}/profile), never a count of a tab's rows.
 *
 * ⚠ A FAILED profile call gives NO counts, never zeros: "0 postings" from a broken
 * request is a claim the page cannot make. A null in a summary that loaded is 0: the
 * rollup leaves a figure null when its source has no row for the title.
 */
class TitleTabCounts
{
    /** tab => the title_summary field it counts. */
    const FIELDS = [
        'positions' => 'positions',
        'jobs' => 'open_postings',
        // Exam windows in five years, not lists (option from the 2026-11-17 review: a tab named
        // Exams read "none" above exams; Candidates already counts what the lists hold).
        'exams' => 'exam_windows_5y',
        'employees' => 'people',
        'candidates' => 'list_eligibles',
        'provisionals' => 'provisionals',
    ];

    /** What a reader is told when the Specification tab has no specification behind it. */
    const NO_SPEC = "We don't have the title specification for this code.";

    /**
     * @param mixed $profile the profile payload (false when the call failed)
     * @return array tab => ['text' => '6,970', 'empty' => bool, 'hint' => ?string]; [] without a summary.
     *   The Specification tab ('description') appears only when the loaded profile has no
     *   spec: then it is empty, says "none" and carries NO_SPEC as its hover hint.
     */
    public static function of($profile): array
    {
        $s = is_array($profile) ? ($profile['summary'] ?? null) : null;
        if (!is_array($s))
            return [];
        $out = [];
        foreach (self::FIELDS as $tab => $f) {
            $n = (int)($s[$f] ?? 0);
            $text = number_format($n);
            if ($tab === 'exams')
                $text = ($n ? number_format($n) : 'none') . ' in 5 yrs';
            $out[$tab] = ['text' => $text, 'empty' => $n === 0];
        }
        if (array_key_exists('spec', $profile) && empty($profile['spec']))
            $out['description'] = ['text' => 'none', 'empty' => true, 'hint' => self::NO_SPEC];
        return $out;
    }
}
