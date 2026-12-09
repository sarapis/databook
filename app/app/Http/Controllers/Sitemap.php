<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\SiteNav;
use App\Custom\WorkspaceNav;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Str;

/**
 * /sitemap.xml: the pages a reader can reach from the menus, every organization's profile,
 * and every public project site. robots.txt names it (and nothing else).
 *
 * It replaces Organizations::sitemap, whose route was commented out (so robots.txt pointed
 * crawlers at 404s on the old databook.wegov.nyc host): that one read the capital series
 * retired in September and indexed a district section some types no longer have.
 *
 * The page list comes from SiteNav, the menus' one owner, so a page leaves the sitemap when
 * it leaves the menus. A group the api cannot answer is left out: the sitemap never 500s,
 * and a partial answer is never cached for long.
 */
class Sitemap extends Controller
{
    private const TTL = 86400;
    private const FAIL_TTL = 600;

    public function show()
    {
        $cached = Cache::get('sitemap:urls');
        if (!is_array($cached)) {
            [$urls, $complete] = self::urls();
            Cache::put('sitemap:urls', $urls, $complete ? self::TTL : self::FAIL_TTL);
            $cached = $urls;
        }
        return response()->view('sitemap', ['urls' => $cached])
            ->header('Content-Type', 'application/xml; charset=utf-8');
    }

    private const TITLE_PAGE = 500;
    public const CONTRACTS_MAX = 500;
    private const TITLE_PAGES_MAX = 20;

    /** @return list<string>|null the codes of every title in use, null if any page failed */
    private static function titleCodes(): ?array
    {
        $codes = [];
        for ($page = 0; $page < self::TITLE_PAGES_MAX; $page++) {
            $res = DatabookAPI::reqOCE('/get/titles/analysis?' . http_build_query(['staff' => 'all', 'sort' => 'code', 'dir' => 'ASC',
                'limit' => self::TITLE_PAGE, 'offset' => $page * self::TITLE_PAGE]), 20);
            if (!is_array($res) || ($res['available'] ?? false) !== true || !is_array($res['rows'] ?? null))
                return null;
            foreach ($res['rows'] as $r)
                if (is_string($r['title_code'] ?? null) && preg_match('/^[0-9A-Za-z]{4,6}$/', $r['title_code']))
                    $codes[$r['title_code']] = true;
            if (count($res['rows']) < self::TITLE_PAGE)
                return array_keys($codes);
        }
        return array_keys($codes);
    }

    /** @return array{0: list<string>, 1: bool} the absolute URLs, and whether every group answered */
    public static function urls(): array
    {
        $urls = [route('root'), route('search'), route('sites'), route('orgs')];
        foreach (SiteNav::dataSections() as $d)
            $urls[] = $d[2];
        foreach (SiteNav::sections() as $section)
            foreach ($section['items'] as $item) {
                $urls[] = $item[1];
                foreach ($item[3] ?? [] as $child)
                    $urls[] = $child[1];
            }
        foreach (SiteNav::aboutLinks() as $l)
            $urls[] = $l['href'];
        $urls[] = route('procurement.datasources');

        $complete = true;
        $orgs = DatabookAPI::req('/get/orgs/directory');
        if (is_array($orgs)) {
            foreach ($orgs as $org)
                if (isset($org['id'], $org['name']) && $org['name'] !== '')
                    $urls[] = route('orgProfile', ['id' => $org['id'], 'orgslug' => Str::slug($org['name'], '-')]);
        } else {
            $complete = false;
        }
        // Every civil-service title in use (2026-12-01): Jobs is 55% of readers' time and the
        // title pages were in no sitemap. Paged at the api's cap (titleanalysis.MAX_LIMIT 500),
        // everyone on the Civil List (staff=all), each title's Overview (/t/{code} only 302s there).
        $titles = self::titleCodes();
        if ($titles === null)
            $complete = false;
        foreach ($titles ?? [] as $code)
            $urls[] = route('titleSection', ['id' => $code, 'section' => 'overview']);
        // Contracts, VERY conservatively (owner, 2026-12-02): only the CONTRACTS_MAX largest
        // registered ones (>= ~$65M each, of ~41k). Contract and vendor pages are the costliest to
        // render and share a site-wide cap of 8 at once (record_render, after the 11-16 scraper);
        // a sitemap of all 41k would keep that cap busy for days. Raise it only after watching
        // that cap's 429s for a week.
        $contracts = DatabookAPI::reqOCE('/oce/contracts?' . http_build_query(['status' => 'Registered', 'sort' => 'amount',
            'order' => 'desc', 'limit' => self::CONTRACTS_MAX, 'page' => 1]), 30);
        if (is_array($contracts) && is_array($contracts['data'] ?? null)) {
            foreach (array_slice($contracts['data'], 0, self::CONTRACTS_MAX) as $c)
                if (preg_match('/^\d{1,12}$/', (string) ($c['ctr_id'] ?? '')))
                    $urls[] = route('procurement.contract', ['id' => $c['ctr_id']]);
        } else {
            $complete = false;
        }
        // Public sites only: projectSites(null) is the anonymous reader's list.
        $sites = WorkspaceNav::projectSites(null);
        if (!$sites)
            $complete = false;
        foreach (array_keys($sites) as $slug)
            $urls[] = route('project-site', ['project' => $slug]);

        // A menu link that only redirects is listed as where it lands (2026-12-01: /help 301s to
        // the Ops site's Help; the menu keeps the short address, the sitemap names the page).
        $redirects = [route('help') => \App\Custom\ProjectSites::url(\App\Custom\ProjectSites::OPS, 'help')];
        $abs = [];
        foreach ($urls as $u) {
            if (!is_string($u) || $u === '')
                continue;
            $u = $redirects[$u] ?? $u;
            $u = str_starts_with($u, '/') ? url($u) : $u;
            if (str_starts_with($u, url('/')))
                $abs[$u] = true;
        }
        return [array_keys($abs), $complete];
    }
}
