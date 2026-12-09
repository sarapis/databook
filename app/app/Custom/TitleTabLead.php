<?php

namespace App\Custom;

use Carbon\Carbon;

/**
 * The first line of each table tab on a title page (sub/title-tab-lead): the newest fact
 * the tab holds, from the rollup (build_title_rollups' title_summary, the one owner of
 * title figures), before the full table. With nothing to show, it says so and why: the
 * design canvas's audit found the empty case is the common one (2,372 of 2,645 titles have
 * no open posting, 2,276 no active list).
 *
 * ⚠ No summary (a failed or empty profile) gives NO lead: a tab never claims "nobody"
 * from a request that broke.
 */
class TitleTabLead
{
    /** The lead for one tab, plain text, or null (no lead for this tab, or no summary). */
    public static function of(string $section, $profile): ?string
    {
        $s = is_array($profile) ? ($profile['summary'] ?? null) : null;
        if (!is_array($s))
            return null;
        $n = fn ($k) => number_format((int)($s[$k] ?? 0));
        $day = fn ($k) => !empty($s[$k]) ? DateText::date($s[$k]) : null;
        $plural = fn ($k, $one, $many) => (int)($s[$k] ?? 0) == 1 ? $one : $many;

        switch ($section) {
            case 'positions':
                if (!($s['positions'] ?? 0))
                    return 'The newest Position Schedule (' . $day('ps_publication') . ') budgets no position in this title.';
                return 'Newest: ' . $n('positions') . ' full-time ' . $plural('positions', 'position', 'positions')
                    . ' in the ' . $day('ps_publication') . ' Position Schedule, at ' . $n('positions_agencies') . ' '
                    . $plural('positions_agencies', 'agency', 'agencies')
                    . (isset($s['positions_mean']) && $s['positions_mean'] !== null
                        ? ', budgeted at $' . number_format((float)$s['positions_mean']) . ' on average (budgeted, not pay received)' : '') . '.';

            case 'jobs':
                if ($s['open_postings'] ?? 0)
                    return 'Newest: ' . $n('open_postings') . ' ' . $plural('open_postings', 'posting', 'postings')
                        // The City's publication date, not Databook's build date (build_title_rollups).
                        . ' open on NYC Jobs as published ' . $day('jobs_as_of') . '.';
                $last = '';
                if (!empty($s['last_posting_closed']))
                    $last = ' The last of the ' . $n('postings_seen') . ' Databook has seen since ' . $day('jobs_seen_since')
                        . ' closed ' . $day('last_posting_closed') . '.';
                elseif (!empty($s['jobs_seen_since']))
                    $last = ($s['postings_seen'] ?? 0)
                        ? ' Databook has seen ' . $n('postings_seen') . ' since ' . $day('jobs_seen_since') . '.'
                        : ' Databook has seen none since ' . $day('jobs_seen_since') . '.';
                return 'No posting is open on NYC Jobs as published ' . $day('jobs_as_of') . '.' . $last;

            case 'employees':
                if (!($s['people'] ?? 0))
                    return 'Nobody holds this title on the ' . $s['cl_year'] . ' Civil List.';
                $pay = '';
                if (isset($s['salaried']) && $s['salaried'] !== null && $s['salaried'] < $s['people'])
                    $pay = $s['salaried'] == 0
                        ? ' All are on an hourly or daily rate.'
                        : ' ' . $n('salaried') . ' on a yearly rate, ' . number_format($s['people'] - $s['salaried']) . ' on an hourly or daily one.';
                return 'Newest: ' . $n('people') . ' ' . $plural('people', 'person', 'people') . ' on the ' . $s['cl_year']
                    . ' Civil List, at ' . $n('people_agencies') . ' ' . $plural('people_agencies', 'agency', 'agencies') . '.' . $pay;

            case 'exams':
                // "Next exam" is safe to state: every future window on DCAS's schedule carries a
                // title code. Past ones are only those LINKED to this title (codes from 2025).
                if (!empty($s['next_exam_close']))
                    return 'Next: the exam takes applications '
                        . (!empty($s['next_exam_open']) && $s['next_exam_open'] > date('Y-m-d') ? 'from ' . $day('next_exam_open') . ' ' : '')
                        . 'until ' . $day('next_exam_close') . '.';
                if (!empty($s['last_exam_close']))
                    return 'No new exam is scheduled. The last window linked to this title closed ' . $day('last_exam_close') . '.';
                if (empty($s['ever_examined']) && !($s['lists'] ?? 0))
                    return 'No exam window, eligible list or certification is on record for this title.';
                return 'No new exam is scheduled, and no past window is linked to this title.';

            case 'candidates':
                if (!($s['lists'] ?? 0))
                    return 'No active eligible list is on record for this title.';
                return 'Newest: ' . $n('list_eligibles') . ' ' . $plural('list_eligibles', 'name', 'names') . ' on '
                    . ((int)$s['lists'] == 1 ? 'its active list' : $n('lists') . ' active lists')
                    . (!empty($s['list_latest_expiry']) ? ', in use until ' . $day('list_latest_expiry') : '') . '.';

            case 'provisionals':
                if (!($s['provisionals'] ?? 0))
                    return 'No one serves provisionally in this title in DCAS’s newest report (' . $day('prov_date') . ').';
                // The report and the Civil List are a year apart: over 100% (0527A: 379 vs 353) says nothing.
                $share = ($s['people'] ?? 0) && $s['provisionals'] <= $s['people'] ? round(100 * $s['provisionals'] / $s['people'], 1) : null;
                return 'Newest: ' . $n('provisionals') . ' ' . $plural('provisionals', 'person serves', 'people serve')
                    . ' provisionally in DCAS’s report of ' . $day('prov_date')
                    . ($share !== null ? ', ' . $share . '% of the ' . $s['cl_year'] . ' Civil List count' : '') . '.';
        }
        return null;
    }
}
