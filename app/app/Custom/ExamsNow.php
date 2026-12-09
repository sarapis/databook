<?php

namespace App\Custom;

use Illuminate\Support\Carbon;

/**
 * The exams page's open and upcoming application windows, in the page's own HTML (SEO review,
 * 2026-12-01). /jobs-exams built every exam in the browser, so a crawler that runs no
 * JavaScript (GPTBot, ClaudeBot, OAI-SearchBot, PerplexityBot) read a spinner and no exam:
 * an assistant asked "which NYC exams are open" found none on Databook's exams page. The
 * page's script still draws the richer cards over these rows; without it, they stand.
 *
 * The same rows as the script's: GET /get/exams, a window accepting applications today
 * (open <= today <= close) or opening later, sorted as the script sorts them (by close date,
 * by open date). "Today" is New York's. LastGood: a failed call serves the last good list.
 * Tests\Feature\ExamsNowTest.
 */
final class ExamsNow
{
    private const KEEP = ['title_code', 'exam_title', 'exam_number', 'application_period_start',
        'application_period_end_date', 'open_competitive_promotion', 'noe_url', 'title_context'];

    /** @return array{now: list<array>, future: list<array>, as_of: ?string}|null */
    public static function get(): ?array
    {
        $rows = LastGood::fetch('exams-now:v1', 600, fn () => self::fetch(), fn ($v) => is_array($v), 60);
        if (!is_array($rows))
            return null;
        $today = Carbon::now('America/New_York')->toDateString();
        $now = $future = [];
        foreach ($rows['rows'] as $r) {
            $s = substr((string) $r['application_period_start'], 0, 10);
            $e = substr((string) $r['application_period_end_date'], 0, 10);
            if ($s <= $today && $e >= $today)
                $now[] = $r;
            elseif ($s > $today)
                $future[] = $r;
        }
        usort($now, fn ($a, $b) => strcmp($a['application_period_end_date'], $b['application_period_end_date']));
        usort($future, fn ($a, $b) => strcmp($a['application_period_start'], $b['application_period_start']));
        return ['now' => $now, 'future' => $future, 'as_of' => $rows['as_of']];
    }

    /** The windows not yet closed, trimmed to what the rows print (the payload is ~1 MB). */
    private static function fetch(): ?array
    {
        $resp = DatabookAPI::reqOCE('/get/exams', 5);
        if (!is_array($resp) || !is_array($resp['rows'] ?? null))
            return null;
        $since = Carbon::now('America/New_York')->subDay()->toDateString();
        $out = [];
        foreach ($resp['rows'] as $r) {
            if (!is_array($r) || !is_string($r['application_period_start'] ?? null) || !is_string($r['application_period_end_date'] ?? null)
                || substr($r['application_period_end_date'], 0, 10) < $since)
                continue;
            $out[] = array_intersect_key($r, array_flip(self::KEEP));
        }
        return ['rows' => $out, 'as_of' => is_string($resp['as_of'] ?? null) ? $resp['as_of'] : null];
    }

    /** "December 14, 2026" from "2026-12-14…", read as written (no time-zone shift). */
    public static function date(?string $d): string
    {
        return is_string($d) && preg_match('/^(\d{4}-\d{2}-\d{2})/', $d, $m)
            ? DateText::date($m[1]) : '—';
    }

    /** Only an http(s) notice is a link (as the script's noeUrl). */
    public static function noticeUrl(array $r): string
    {
        $u = trim((string) ($r['noe_url'] ?? ''));
        return preg_match('~^https?://~i', $u) ? $u : 'https://www.nyc.gov/site/dcas/employment/take-an-exam.page';
    }

    public static function titleUrl(array $r): ?string
    {
        $code = (string) ($r['title_code'] ?? '');
        return preg_match('/^[0-9A-Za-z]{4,6}$/', $code) ? route('titleSection', ['id' => $code, 'section' => 'overview']) : null;
    }
}
