<?php

namespace App\Custom;

/**
 * The salary block in a title page's header (sub/titleheader): the SHAPE a title's rate
 * lines take in the City's civil service titles dataset, and what to draw for it.
 *
 * Measured 2026-10-26 on all 3,385 lines of 2,629 codes (the design canvas's audit):
 * 2,212 codes have one line; 44 have several lines at the same rate (hours or union
 * differ: Community Assistant); 373 have different rates, mostly by assignment level
 * (Clerical Associate: four levels, each also with an hourly line); 362 lines are a
 * single figure, min = max (Staff Nurse: six fixed rates); 217 lines are under $1,000,
 * an hourly or daily rate whose unit the dataset never names; 4 lines have no rate.
 *
 * ⚠ A yearly figure and an hourly/daily one are never drawn on one axis, and a line
 * with no rate is "no rate published", never $0.
 */
class TitleRates
{
    /** A yearly rate is at least this; below it the line is an hourly or daily rate. */
    const YEARLY_MIN = 1000;

    /**
     * @param array $rows the title's rows from /get/titles/{id} (one per rate line)
     * @return array{shape: string, ranges: array, low: ?float, high: ?float, other: ?array,
     *               lines: int, unpublished: int, hours: array}
     *   shape: 'range' (one yearly range), 'levels' (several yearly ranges), 'fixed'
     *   (yearly single figures), 'other' (only hourly/daily lines), 'none' (no rate).
     */
    public static function of(array $rows): array
    {
        $yearly = $other = $hours = [];
        $unpublished = 0;
        foreach ($rows as $r) {
            $max = self::num($r['Maximum Salary Rate'] ?? null);
            $min = self::num($r['Minimum Salary Rate'] ?? null) ?: $max;
            if ($h = self::hours($r['Standard Hours'] ?? null))
                $hours[] = $h;
            if (!$max) {
                $unpublished++;
                continue;
            }
            $line = ['min' => $min, 'max' => $max, 'level' => trim((string)($r['Assignment Level'] ?? '')), 'hours' => $h];
            if ($max >= self::YEARLY_MIN)
                $yearly[] = $line;
            else
                $other[] = $line;
        }
        $ranges = [];
        foreach ($yearly as $l) {
            $k = $l['min'] . '-' . $l['max'];
            $ranges[$k] ??= ['min' => $l['min'], 'max' => $l['max'], 'levels' => [], 'hours' => []];
            if ($l['level'] !== '')
                $ranges[$k]['levels'][] = $l['level'];
            if ($l['hours'])
                $ranges[$k]['hours'][] = $l['hours'];
        }
        usort($ranges, fn ($a, $b) => [$a['min'], $a['max']] <=> [$b['min'], $b['max']]);
        $low = $yearly ? min(array_column($yearly, 'min')) : null;
        $high = $yearly ? max(array_column($yearly, 'max')) : null;
        $span = $high > $low ? $high - $low : 0;
        foreach ($ranges as &$r) {
            $r['levels'] = array_values(array_unique($r['levels']));
            $r['hours'] = array_values(array_unique($r['hours']));
            // Where the range sits on the block's own axis, [low, high], in percent.
            $r['left'] = $span ? round(($r['min'] - $low) / $span * 100, 1) : 0;
            $r['width'] = $span ? round(($r['max'] - $r['min']) / $span * 100, 1) : 100;
        }
        unset($r);
        $fixed = $ranges && !array_filter($ranges, fn ($r) => $r['min'] != $r['max']);
        $shape = !$ranges ? ($other ? 'other' : 'none')
            : ($fixed ? 'fixed' : (count($ranges) == 1 ? 'range' : 'levels'));
        // Kept as strings ("37.5"): as array keys PHP would turn "40" into int 40.
        $h = array_values(array_unique($hours));
        sort($h, SORT_NUMERIC);
        return [
            'shape' => $shape,
            'ranges' => $ranges,
            'low' => $low,
            'high' => $high,
            'other' => $other ? ['low' => min(array_column($other, 'min')), 'high' => max(array_column($other, 'max'))] : null,
            'lines' => count($rows),
            'unpublished' => $unpublished,
            'hours' => $h,
        ];
    }

    /** Below this a line's "Standard Hours" is not a working week: per-hour lines carry "1.00". */
    const WEEK_MIN = 5;

    /** "35", "35 or 40", "35, 37.5 or 40" (hours a week), or null. */
    public static function hoursText(array $hours): ?string
    {
        $hours = array_values(array_filter($hours, fn ($h) => (float)$h >= self::WEEK_MIN));
        if (!$hours)
            return null;
        $last = array_pop($hours);
        return $hours ? implode(', ', $hours) . " or $last" : (string)$last;
    }

    private static function num($v): ?float
    {
        if ($v === null || $v === '')
            return null;
        $n = (float)str_replace([',', '$'], '', (string)$v);
        return $n > 0 ? $n : null;
    }

    /** "35.00" -> "35", "37.50" -> "37.5"; null for none. */
    private static function hours($v): ?string
    {
        $n = self::num($v);
        return $n ? rtrim(rtrim(number_format($n, 2, '.', ''), '0'), '.') : null;
    }
}
