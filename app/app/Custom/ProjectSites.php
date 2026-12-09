<?php

namespace App\Custom;

/**
 * ONE owner of a project site's ADDRESS: every project, Databook Ops included, lives at
 * /sites/{slug}/… (the api's projectsites.site_root says the same).
 *
 * Ops ran About, at /about/…, from 2026-10-29 until the owner separated them again on
 * 2026-10-30 (docs/ONE-MENU-PLAN.md §4): About is its own pages, Ops its own project. Its
 * /about/… addresses of those two days 301 to /sites/ops/… (routes/web.php).
 */
class ProjectSites
{
    /** The Databook Ops project (was databook-maintenance until 2026-10-29). */
    public const OPS = 'ops';

    /** Improve Databook AI (owner, 2026-11-25): its site holds the public evals' pages. */
    public const AI = 'databook-ai';

    /** A project's site, or one of its pages: '/sites/{slug}[/{path}]'. */
    public static function url(string $slug, ?string $path = null): string
    {
        return '/sites/' . $slug . ($path !== null && $path !== '' ? '/' . ltrim($path, '/') : '');
    }
}
