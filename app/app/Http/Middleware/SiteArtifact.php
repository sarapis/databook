<?php

namespace App\Http\Middleware;

use App\Custom\DatabookAPI;
use App\Http\Controllers\ProjectSite;
use Closure;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\View;

/**
 * `site-artifact:<project>`: a Databook page that is one of a project's ARTIFACTS
 * (docs/PROJECT-SITES-PLAN.md decisions 20-21) renders inside that project's site
 * frame: the site header, the artifacts across the top, the site's pages down the
 * side. The page itself is unchanged; the base layout wraps its `content` when the
 * view has `$siteFrame` (layout.blade.php, project-site/_frame).
 *
 * ⚠ A page is framed only while the project has a live version that LISTS it
 * (manifest `project.artifacts`). No live version, the api down, or a page the
 * project does not list: the page renders exactly as it did before, never a 500.
 * The one exception: the api down with no restricted-route list kept, a 503 (below).
 *
 * ⚠ Cached 60s, and only a version the api actually served: these pages are the
 * crawler's favourite target, and a remembered failure would unframe them for the
 * TTL (the reqOCE + Cache::remember trap). A new publish shows within a minute.
 */
class SiteArtifact
{
    public const TTL = 60;

    public function handle(Request $request, Closure $next, string $project)
    {
        $site = self::live($project, $failed);
        // A members-only page for a non-member, or a draft page for anyone but an editor
        // (decision 38): the api names the routes this viewer may not open. ⚠ Fails CLOSED:
        // with the api unreachable, the last list the public view carried still applies
        // (kept a week), so an outage never opens a members-only page to everyone. With NO
        // list kept (the cache was just cleared, as every deploy does) the page is the 503
        // page until the api answers: it was `[]`, every page open (review 2026-11-14 L3).
        $route = $request->route() ? $request->route()->getName() : null;
        $restricted = $site !== null ? ($site['restricted_routes'] ?? [])
                                     : Cache::get(self::restrictedKey($project));
        if ($restricted === null && $failed)
            \App\Custom\Unavailable::abort();
        if ($route && in_array($route, $restricted ?? [], true))
            abort(404);
        if ($site !== null) {
            $frame = ProjectSite::frame($site, $project, $request);
            if ($frame !== null)
                View::share('siteFrame', $frame);
        }
        $response = $next($request);
        // Rendered for one signed-in viewer, who may be a member (decision 39).
        if (DatabookAPI::userToken() && method_exists($response, 'header'))
            $response->header('Cache-Control', 'private, no-store');
        return $response;
    }

    public static function cacheKey(string $project): string
    {
        return 'site_frame:' . $project;
    }

    /** The public view's restricted routes, kept long: what an outage falls back to. */
    public static function restrictedKey(string $project): string
    {
        return 'site_restricted:' . $project;
    }

    /**
     * The live version as this viewer sees it, or null. ⚠ Only the PUBLIC view is cached
     * (one copy per project, shared by everyone): a signed-in viewer's may hold what only
     * members see, so it is fetched for them each time and never stored (decision 39).
     */
    public static function live(string $project, ?bool &$failed = null): ?array
    {
        $failed = false;
        $viewer = DatabookAPI::userToken() !== null;
        $key = self::cacheKey($project);
        if (!$viewer) {
            $hit = Cache::get($key);
            if (is_array($hit))
                return $hit;
        }
        $uri = '/project-sites/' . rawurlencode($project);
        $site = $viewer ? DatabookAPI::siteReq($uri, 5) : DatabookAPI::reqOCE($uri, 5);
        // $failed: the call itself failed (false), as against an answer with no live version.
        $failed = $site === false;
        if (!is_array($site) || !isset($site['manifest']['docs']))
            return null;
        // Only what the frame reads: the manifest's project block and its docs, never
        // the fragments (the whole compiled site, for every page view).
        // Decision 22 adds the public questions' citations (to list those citing a page)
        // and the comments on artifacts; never a question's members-only text.
        $questions = [];
        foreach ($site['manifest']['questions'] ?? [] as $q) {
            if (($q['audience'] ?? '') === 'public' && empty($q['hidden']))
                $questions[] = array_intersect_key($q, array_flip(['slug', 'id', 'number', 'audience', 'see', 'body', 'doc', 'section']));
        }
        $slim = ['manifest' => ['project' => $site['manifest']['project'] ?? [],
                                'docs' => $site['manifest']['docs'],
                                'questions' => $questions,
                                'counts' => $site['manifest']['counts'] ?? []],
                 'comments' => ['artifacts' => $site['comments']['artifacts'] ?? []],
                 'version' => $site['version'] ?? null, 'noindex' => $site['noindex'] ?? true,
                 'sample' => $site['sample'] ?? [],
                 // The Home card's "Get involved" line: a few headings, not the page.
                 'involvedWays' => ProjectSite::involvedWays($site['fragments']['get-involved'] ?? null),
                 'restricted_routes' => $site['restricted_routes'] ?? [],
                 'viewer' => $site['viewer'] ?? ['member' => false, 'manager' => false],
                 // What waits on THIS viewer (decision 45): signed in only, so never in the cached copy.
                 'waiting' => $viewer ? ($site['waiting'] ?? null) : null];
        if (!$viewer) {
            Cache::put($key, $slim, self::TTL);
            Cache::put(self::restrictedKey($project), $slim['restricted_routes'], 7 * 86400);
        }
        return $slim;
    }
}
