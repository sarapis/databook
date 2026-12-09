<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\WorkspaceNav;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Cache;

/**
 * /sites: the Projects area's own page (owner, 2026-10-23), for everyone, signed in or
 * not: every project site the reader may open, as cards. The app bar's Projects menu
 * opens with it ("All projects", SiteNav::projectsHome) and a project site's "← Projects"
 * leads here. Until now /sites 301'd to /workspace, and signed in "All projects" was
 * /my/projects, a Workspace page, so the bar marked Workspace.
 *
 * The public list is GET /project-sites (it never lists a private site). A signed-in
 * member also sees the private sites they belong to (WorkspaceNav::projectSites, the
 * Projects menu's own list), marked members only, and their page is never shared by a
 * cache. An api that cannot answer says so on the page: never a 404, never a 500.
 */
class ProjectsIndex extends Controller
{
    public function show(Request $request)
    {
        $me = config('identity.enabled') ? $request->attributes->get('me') : null;
        $list = DatabookAPI::reqOCE('/project-sites', 5);
        $public = [];
        if (is_array($list) && is_array($list['projects'] ?? null))
            foreach ($list['projects'] as $p)
                if (is_string($p['project'] ?? null) && $p['project'] !== '')
                    $public[$p['project']] = ['name' => (string) ($p['name'] ?? $p['project']), 'tagline' => (string) ($p['tagline'] ?? '')]
                        + self::figures($p);
        foreach ($public as $slug => $s)
            if ($s['figure'] === null)
                $public[$slug]['figure'] = self::homePageFigure($slug);
        $sites = [];
        foreach ($public as $slug => $s)
            $sites[$slug] = $s + ['members' => false];
        if ($me)
            foreach (WorkspaceNav::projectSites($me) as $slug => $s)
                if (!isset($sites[$slug]))
                    $sites[$slug] = $s + ['members' => true, 'documents' => null, 'open' => null, 'updated' => null, 'figure' => null];
        // The strip under the cards: the open questions a public reader can open, summed over
        // the sites the api counted (a members-only site's are not in its list); null if none said.
        $counted = array_filter(array_column($public, 'open'), 'is_int');
        $response = response()->view('sites', [
            'pagetitle' => 'Projects',
            'sites' => $sites,
            'openTotal' => $counted ? array_sum($counted) : null,
            'unavailable' => !is_array($list) && !$sites,
            'signedIn' => (bool) $me,
        ]);
        return $me ? $response->header('Cache-Control', 'private, no-store') : $response;
    }

    /**
     * A card's figures from GET /project-sites: documents counted by the rule each site's
     * own Home uses (ProjectSite::documents), its open questions as Home counts them, when
     * its live version was published, and its one lead figure (projectsites.lead_figure: its
     * Home's first, as a document marks it). Null when the api did not say, never zero.
     */
    public static function figures(array $p): array
    {
        $docs = is_array($p['docs'] ?? null) ? $p['docs'] : null;
        return [
            'documents' => $docs === null ? null : count(ProjectSite::documents(['manifest' => ['docs' => $docs]])),
            'open' => is_int($p['open_questions'] ?? null) ? $p['open_questions'] : null,
            'updated' => is_string($p['published_at'] ?? null) ? substr($p['published_at'], 0, 10) : null,
            'figure' => self::figure($p['figure'] ?? null),
        ];
    }

    /**
     * The lead figure of a project whose Home is a page of its own rather than a document
     * (`project.home` names a route), so no document marks a figure for the api to send:
     * the number that page shows, read from the endpoint it reads, never measured here.
     * Owner, 2026-11-05: Digital Services leads with its renewal queue, Ops with its evals.
     *   - Digital Services: the Renewal Review Queue's count (/oce/digital-reform/all's
     *     `expiring.summary.count`, the Contracts page's "Expiring before" figure, and the
     *     MCP overview's), cached an hour; a failed read is kept a minute, then retried.
     *   - Ops: the latest public eval run's right share, as its Home states it, read through
     *     PublicEvals::read (the Home's own call and cache key).
     * Null when the endpoint cannot say: the card then has no figure, never a zero.
     */
    private static function homePageFigure(string $slug): ?array
    {
        if ($slug === WorkspaceNav::DS_PROJECT) {
            $q = Cache::get('projects_index:ds_queue');
            if (!is_array($q)) {
                $all = DatabookAPI::reqOCE('/oce/digital-reform/all?expiring_limit=1&contract_limit=1&vendor_limit=1', 8);
                $exp = is_array($all) ? ($all['expiring'] ?? null) : null;
                $n = is_array($exp) ? ($exp['summary']['count'] ?? null) : null;
                $year = substr((string) ($exp['scope']['horizon'] ?? ''), 0, 4);
                $q = is_int($n) && $n > 0 && ctype_digit($year) ? ['count' => $n, 'year' => $year] : null;
                Cache::put('projects_index:ds_queue', $q ?? false, $q ? 3600 : 60);
            }
            return is_array($q) ? ['value' => number_format($q['count']), 'suffix' => '',
                'label' => "technology contracts expire before {$q['year']}"] : null;
        }
        if ($slug === PublicEvals::PROJECT) {
            $runs = PublicEvals::read('/oce/evals/public', 'public_evals:runs', 'runs')['runs'] ?? [];
            $s = is_array($runs[0] ?? null) ? ($runs[0]['summary'] ?? null) : null;
            $share = is_array($s) ? ($s['right_share'] ?? null) : null;
            return is_numeric($share) ? ['value' => number_format($share * 100, 1), 'suffix' => '%',
                'label' => 'of judged test questions answered right, latest run'] : null;
        }
        return null;
    }

    /** The lead figure, only as strings and only with a value: anything else is no figure. */
    private static function figure($f): ?array
    {
        if (!is_array($f) || !is_scalar($f['value'] ?? null) || trim((string) $f['value']) === '')
            return null;
        return ['value' => (string) $f['value'],
                'suffix' => is_scalar($f['suffix'] ?? null) ? (string) $f['suffix'] : '',
                'label' => is_scalar($f['label'] ?? null) ? (string) $f['label'] : ''];
    }
}
