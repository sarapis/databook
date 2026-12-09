<?php

namespace App\Custom;

/**
 * Dates as a reader sees them: ONE format site-wide, "March 31, 2030" (owner, 2026-12-04).
 *
 * Every date a page prints goes through here; the api's sentences and emails through
 * api/modules/datetext.py, scripts through DBDate (public/js/db-date.js). All three are
 * pinned to one table of cases, tests/fixtures/date-text.json (DateTextTest here,
 * api/tests/test_date_text.py there), and test_date_text.py fails on a view, class or
 * script that formats a reader's date itself.
 *
 *   date()      "March 31, 2030"
 *   dateTime()  "March 31, 2030, 3:15 pm" (a date-only value stays a date)
 *   month()     "March 2030"
 *   monthDay()  "March 31", only where the line already gives the year
 *   order()     "2030-03-31", the key a table sorts a formatted date by (data-order; never shown)
 *   sentence()  every MM/DD/YYYY or YYYY-MM-DD inside a text written as date()
 *
 * A date-only value is read as written; a timestamp with an offset is shown in New York
 * time. A value that does not parse comes back unchanged (it is still what the City
 * published); null and "" are null. DISPLAY only: machine dates (inputs, URLs, JSON,
 * feeds, sitemaps, calendar files) stay ISO.
 */
class DateText
{
    const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June',
                    'July', 'August', 'September', 'October', 'November', 'December'];

    const ISO = '/^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?\s*(Z|[+-]\d{2}(?::?\d{2})?)?)?$/';
    const COMPACT = '/^(\d{4})(\d{2})(\d{2})$/';
    const US = '/^(\d{1,2})\/(\d{1,2})\/(\d{4})(?:\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([AaPp][Mm])?)?$/';
    const YM = '/^(\d{4})-(\d{2})$/';
    /** Its own output read back ("March 31, 2030"). */
    const LONG = '/^(January|February|March|April|May|June|July|August|September|October|November|December) (\d{1,2}), (\d{4})$/';
    const IN_SENTENCE = '~(?<![\w/-])(?:(\d{1,2})/(\d{1,2})/(\d{4})|(\d{4})-(\d{2})-(\d{2}))(?:(?:,?\s+|T)(\d{1,2}):(\d{2})(?::\d{2}(?:\.\d+)?([+-]\d{2}(?::?\d{2})?)?)?(?:\s*([AaPp][Mm])(?![A-Za-z])|(Z))?(?![\w:]))?(?![\w/-]|\.\d)~';
    /** Left exactly as they are: a URL, a markdown link's target, and `code`. */
    const KEEP = '~https?://\S+|\]\([^)]*\)|`[^`]*`~';

    /** [y, m, d, ?[h, i], isMonthOnly] in New York, or null when the value is not a date. */
    private static function parse($v): ?array
    {
        if ($v instanceof \DateTimeInterface) {
            // A date object at midnight is a DATE (Carbon::create(2028, 3, 1) is midnight UTC): read it as
            // written, never shifted into New York's evening before.
            if ($v->format('H:i:s.u') === '00:00:00.000000')
                return [(int) $v->format('Y'), (int) $v->format('n'), (int) $v->format('j'), null, false];
            $t = \DateTimeImmutable::createFromInterface($v)->setTimezone(new \DateTimeZone('America/New_York'));
            return [(int) $t->format('Y'), (int) $t->format('n'), (int) $t->format('j'), [(int) $t->format('G'), (int) $t->format('i')], false];
        }
        if (!is_string($v) && !is_int($v))
            return null;
        $s = trim((string) $v);
        if (preg_match(self::ISO, $s, $m)) {
            [$y, $mo, $d] = [(int) $m[1], (int) $m[2], (int) $m[3]];
            if (!checkdate($mo, $d, $y))
                return null;
            if (($m[4] ?? '') === '')
                return [$y, $mo, $d, null, false];
            $h = (int) $m[4]; $i = (int) $m[5]; $sec = (int) ($m[6] ?? 0);
            $tz = $m[7] ?? '';
            if ($tz !== '') {
                $t = new \DateTimeImmutable(sprintf('%04d-%02d-%02dT%02d:%02d:%02d%s', $y, $mo, $d, $h, $i, $sec, $tz === 'Z' ? '+00:00' : substr($tz, 0, 3) . ':' . (substr(str_replace(':', '', $tz), 3, 2) ?: '00')));
                $t = $t->setTimezone(new \DateTimeZone('America/New_York'));
                return [(int) $t->format('Y'), (int) $t->format('n'), (int) $t->format('j'), [(int) $t->format('G'), (int) $t->format('i')], false];
            }
            return [$y, $mo, $d, [$h, $i], false];
        }
        if (preg_match(self::COMPACT, $s, $m))
            return checkdate((int) $m[2], (int) $m[3], (int) $m[1]) ? [(int) $m[1], (int) $m[2], (int) $m[3], null, false] : null;
        if (preg_match(self::US, $s, $m)) {
            [$mo, $d, $y] = [(int) $m[1], (int) $m[2], (int) $m[3]];
            if (!checkdate($mo, $d, $y))
                return null;
            if (($m[4] ?? '') === '')
                return [$y, $mo, $d, null, false];
            $h = (int) $m[4];
            if (($m[7] ?? '') !== '')
                $h = $h % 12 + (strtolower($m[7]) === 'pm' ? 12 : 0);
            return [$y, $mo, $d, [$h, (int) $m[5]], false];
        }
        if (preg_match(self::LONG, $s, $m)) {
            $mo = array_search($m[1], self::MONTHS) + 1;
            return checkdate($mo, (int) $m[2], (int) $m[3]) ? [(int) $m[3], $mo, (int) $m[2], null, false] : null;
        }
        if (preg_match(self::YM, $s, $m) && (int) $m[2] >= 1 && (int) $m[2] <= 12)
            return [(int) $m[1], (int) $m[2], 1, null, true];
        return null;
    }

    private static function blank($v): bool
    {
        return $v === null || (is_string($v) && trim($v) === '');
    }

    /** "March 31, 2030"; a value that is not a date unchanged; null/"" -> null. */
    public static function date($v): ?string
    {
        if (self::blank($v))
            return null;
        $p = self::parse($v);
        if (!$p || $p[4])
            return is_string($v) ? $v : null;
        return self::MONTHS[$p[1] - 1] . ' ' . $p[2] . ', ' . $p[0];
    }

    /** "March 31, 2030, 3:15 pm"; a date-only value as date(). */
    public static function dateTime($v): ?string
    {
        if (self::blank($v))
            return null;
        $p = self::parse($v);
        if (!$p || $p[3] === null)
            return self::date($v);
        [$h, $i] = $p[3];
        return self::MONTHS[$p[1] - 1] . ' ' . $p[2] . ', ' . $p[0] . ', ' . (($h % 12) ?: 12) . ':' . sprintf('%02d', $i) . ' ' . ($h < 12 ? 'am' : 'pm');
    }

    /** "March 2030". */
    public static function month($v): ?string
    {
        if (self::blank($v))
            return null;
        $p = self::parse($v);
        return $p ? self::MONTHS[$p[1] - 1] . ' ' . $p[0] : (is_string($v) ? $v : null);
    }

    /** "March 31", only where the line already gives the year. */
    public static function monthDay($v): ?string
    {
        if (self::blank($v))
            return null;
        $p = self::parse($v);
        if (!$p || $p[4])
            return is_string($v) ? $v : null;
        return self::MONTHS[$p[1] - 1] . ' ' . $p[2];
    }

    /** "2030-03-31": the key a table sorts a formatted date by; "" when it is not a date. */
    public static function order($v): string
    {
        if (self::blank($v))
            return '';
        $p = self::parse($v);
        return $p ? sprintf('%04d-%02d-%02d', $p[0], $p[1], $p[2]) : '';
    }

    /** Every whole MM/DD/YYYY or YYYY-MM-DD in a text written as date(); the rest as it is. */
    public static function sentence($text): ?string
    {
        if ($text === null || $text === '')
            return $text;
        $one = function ($m) {
            [$y, $mo, $d] = ($m[3] ?? '') !== '' ? [(int) $m[3], (int) $m[1], (int) $m[2]] : [(int) $m[4], (int) $m[5], (int) $m[6]];
            if (!checkdate($mo, $d, $y))
                return $m[0];
            if (($m[7] ?? '') !== '') {
                [$h, $i, $ap] = [(int) $m[7], (int) $m[8], strtolower($m[10] ?? '')];
                $tz = ($m[9] ?? '') !== '' ? $m[9] : ($m[11] ?? '');
                if ($i > 59 || $h > ($ap !== '' ? 12 : 23))
                    return $m[0];
                if ($tz !== '')                     // an instant: shown in New York time, as dateTime() does
                    return self::dateTime(sprintf('%04d-%02d-%02d %02d:%02d:00%s', $y, $mo, $d, $h, $i, $tz));
                if ($ap !== '')
                    $h = $h % 12 + ($ap === 'pm' ? 12 : 0);
                if ($h || $i)                       // midnight ("12:00:00 AM", "00:00") is a date-only stamp
                    return self::dateTime(sprintf('%04d-%02d-%02d %02d:%02d', $y, $mo, $d, $h, $i));
            }
            return self::MONTHS[$mo - 1] . ' ' . $d . ', ' . $y;
        };
        $s = (string) $text;
        $parts = preg_split(self::KEEP, $s, -1, PREG_SPLIT_OFFSET_CAPTURE);
        preg_match_all(self::KEEP, $s, $keep);
        $out = '';
        foreach ($parts as $n => [$part, $_])
            $out .= preg_replace_callback(self::IN_SENTENCE, $one, $part) . ($keep[0][$n] ?? '');
        return $out;
    }
}
