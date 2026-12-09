<?php

namespace App\Custom;

use Illuminate\Support\Facades\Cache;

/**
 * An organization's own news on its profile (docs/PROJECT-NEWS-PLAN.md §7): the About band
 * and the News tab ("Meetings" for a community board). The payload is the api's
 * (/oce/org-news/{id}, modules/citynews.org_payload); this class decides only which
 * profiles carry the tab and what the tab is called.
 *
 * ⚠ FAILS SOFT, like DigitalServicesScope: the org header calls has() on every profile
 * page, and an api outage must remove the tab, never the page. A failed read is remembered
 * apart for a minute and never stored as an answer; a failed payload is never cached (test_org_news.py).
 */
class OrgNews
{
    private const ORGS_KEY = 'org_news_orgs_v1';

    /**
     * @return int[]|null the organizations whose news Databook reads, or null when the api could not say. Only an
     * answer is cached (an hour); a failure is remembered apart for a minute, so an outage does not hold every profile
     * on a 10 s call, and is never stored as "no organization" (review of #1649: the tab 404'd instead of a 503).
     */
    public static function orgIds(): ?array
    {
        $cached = Cache::get(self::ORGS_KEY);
        if (is_array($cached)) {
            return $cached;
        }
        if (Cache::get(self::ORGS_KEY . ':failed')) {
            return null;
        }
        $d = DatabookAPI::reqOCE('/oce/org-news/orgs', 10);
        if (!is_array($d) || !isset($d['org_ids']) || !is_array($d['org_ids'])) {
            Cache::put(self::ORGS_KEY . ':failed', true, 60);
            return null;
        }
        $ids = array_map('intval', $d['org_ids']);
        Cache::put(self::ORGS_KEY, $ids, 3600);
        return $ids;
    }

    /** Whether the org has a News tab: null when the api could not say (the header leaves the tab out, the tab 503s). */
    public static function has($orgId): ?bool
    {
        $ids = self::orgIds();
        return $ids === null ? null : in_array((int) $orgId, $ids, true);
    }

    /** The org's news payload, or null when the api could not answer (the band and tab then say so). */
    public static function get($orgId): ?array
    {
        $key = 'org_news:' . (int) $orgId;
        $cached = Cache::get($key);
        if (is_array($cached)) {
            return $cached;
        }
        $d = DatabookAPI::reqOCE('/oce/org-news/' . (int) $orgId, 10);
        if (!is_array($d) || !isset($d['items'], $d['ahead'], $d['sources'])) {
            return null;
        }
        Cache::put($key, $d, 600);
        return $d;
    }

    /**
     * The community board of a community district (the district page's "coming up" band), as
     * ['id', 'name', 'shown_name', 'type'], or null: no board, or the api could not answer
     * (cached a minute then, a day otherwise). The district's org link is the register's
     * `communityDistrictId`, read through the same endpoint the page's "Represented by" line uses.
     */
    public static function boardOf($cd): ?array
    {
        if (!ctype_digit((string) $cd)) {
            return null;
        }
        $key = 'org_news_board_v1:' . $cd;
        $cached = Cache::get($key);
        if (is_array($cached)) {
            return $cached['org'] ?: null;
        }
        $rows = DatabookAPI::req('/get/orgs/bycd/' . rawurlencode((string) $cd));
        $board = null;
        foreach (is_array($rows) ? $rows : [] as $r) {
            if (is_array($r) && self::isBoard($r) && isset($r['id'])) {
                $board = ['id' => (int) $r['id'], 'name' => (string) ($r['name'] ?? ''),
                    'shown_name' => (string) ($r['shown_name'] ?? ($r['name'] ?? '')), 'type' => $r['type']];
                break;
            }
        }
        Cache::put($key, ['org' => $board], is_array($rows) ? 86400 : 60);
        return $board;
    }

    /**
     * The home page's "News from the City" payload (/oce/city-news, citynews.city_payload), or null:
     * not a payload, or a kept one more than two days old (LastGood serves the last good answer
     * through an outage, and two-week-old news is not news).
     */
    public static function cityNews($d): ?array
    {
        if (!is_array($d) || !isset($d['items'], $d['groups'], $d['week'], $d['meetings'], $d['today'])) {
            return null;
        }
        return strtotime((string) $d['today']) >= strtotime('-2 days') ? $d : null;
    }

    /**
     * The News page's payload (/oce/city-news/all, citynews.news_page_payload), or null when the
     * api could not answer (the page then says so and still shows the City Record's notices).
     * Cached 10 minutes; a failure is never cached.
     */
    public static function newsPage(): ?array
    {
        $cached = Cache::get('city_news_page_v1');
        if (is_array($cached)) {
            return $cached;
        }
        $d = DatabookAPI::reqOCE('/oce/city-news/all', 5);
        if (!is_array($d) || !isset($d['items'], $d['groups'], $d['meetings'])) {
            return null;
        }
        // A calendar part that could not be read is kept only a minute (as _rememberValid), not the full ten.
        Cache::put('city_news_page_v1', $d, empty($d['calendar']['unavailable']) ? 600 : 60);
        return $d;
    }

    /** A community board's tab is its meetings; everyone else's is news. */
    public static function isBoard(array $org): bool
    {
        return ($org['type'] ?? '') === 'Community Board';
    }

    public static function tabLabel(array $org): string
    {
        return self::isBoard($org) ? 'Meetings' : 'News';
    }

    public static function tabUrl(array $org): string
    {
        return route('orgSection', ['id' => (int) $org['id'],
            'orgslug' => \Illuminate\Support\Str::slug($org['name'] ?? '', '-') ?: 'org', 'section' => 'news']);
    }

    /** "Read twice a day" from a source's every_hours. */
    public static function cadence($hours): string
    {
        $h = (float) $hours;
        if ($h >= 24) {
            return 'daily';
        }
        if ($h >= 12) {
            return 'twice a day';
        }
        return 'every ' . rtrim(rtrim(number_format($h, 1), '0'), '.') . ' hours';
    }

    /** The most frequent cadence among the org's sources, for the band's one line. */
    public static function bandCadence(array $sources): string
    {
        $hours = array_map(fn ($s) => (float) ($s['every_hours'] ?? 12), $sources);
        return $hours ? self::cadence(min($hours)) : 'daily';
    }
}
