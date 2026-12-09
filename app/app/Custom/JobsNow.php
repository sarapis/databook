<?php

namespace App\Custom;

use Illuminate\Support\Str;

/**
 * /jobs' open postings in the page's own HTML (SEO review, 2026-12-02). The page built every
 * posting in the browser, so a crawler that runs no script (GPTBot, ClaudeBot, OAI-SearchBot)
 * read a spinner: 0 of 1,329 open postings. GET /get/jobs/open serves them by the one rule
 * (modules/jobpostings, the same fold js/db-job-postings.js applies); the page prints them as a
 * plain list the script removes when it draws its cards. LastGood: a failed call serves the
 * last good list, or nothing (the page renders as before). Tests\Feature\JobsNowTest.
 */
final class JobsNow
{
    /** @return array{rows: list<array>, total: int}|null */
    public static function get(): ?array
    {
        $v = LastGood::fetch('jobs-open:v1', 600, function () {
            $r = DatabookAPI::reqOCE('/get/jobs/open', 5);
            return is_array($r) && is_array($r['rows'] ?? null) && is_int($r['total'] ?? null) ? $r : null;
        }, fn ($v) => is_array($v), 60);
        return is_array($v) && $v['rows'] ? $v : null;
    }

    public static function titleUrl(array $r): ?string
    {
        $code = (string) ($r['title_code'] ?? '');
        return preg_match('/^[0-9A-Za-z]{4,6}$/', $code) && $code !== '00000'
            ? route('titleSection', ['id' => $code, 'section' => 'overview']) : null;
    }

    public static function agency(array $r): array
    {
        $name = (string) (($r['wegov-org-name'] ?? '') ?: ($r['Agency'] ?? ''));
        $id = (string) ($r['wegov-org-id'] ?? '');
        return [$name, ctype_digit($id) && $name !== '' ? url('/o/' . $id . '-' . Str::slug($name, '-') . '/jobs') : null];
    }

    /** "$68,214 – $125,000 a year", from the posting's own range and frequency; '' without one. */
    public static function salary(array $r): string
    {
        $from = (float) ($r['Salary Range From'] ?? 0);
        $to = (float) ($r['Salary Range To'] ?? 0);
        if ($from <= 0 && $to <= 0)
            return '';
        $f = fn ($v) => '$' . number_format($v, $v < 1000 && fmod($v, 1) ? 2 : 0);
        $per = ['annual' => ' a year', 'hourly' => ' an hour', 'daily' => ' a day'][strtolower(trim((string) ($r['Salary Frequency'] ?? '')))] ?? '';
        return ($from > 0 && $to > 0 && $from != $to ? $f($from) . ' – ' . $f($to) : $f(max($from, $to))) . $per;
    }

    public static function detailsUrl(array $r): ?string
    {
        $id = (string) ($r['Job ID'] ?? '');
        return ctype_digit($id) ? 'https://cityjobs.nyc.gov/jobs?q=' . $id : null;
    }
}
