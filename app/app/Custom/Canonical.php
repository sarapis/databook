<?php

namespace App\Custom;

/**
 * The page's ONE canonical URL (SEO review, 2026-12-01). sub/head emits it as
 * <link rel="canonical"> on every page; no view declares its own.
 *
 * Before: 46 views declared `<meta rel="canonical">`, which no search engine reads (a canonical
 * is a <link>), and many named the wrong page: every title tab named /titles, every org tab the
 * org's profile. Made into <link>s as they stood, they would have dropped those tabs from the
 * index. And organization.blade.php linked getbootstrap.com's modal docs as its canonical.
 *
 * The rule: this site's host, the path as requested, no query string (sorts, filters, pages and
 * `?from=` are views of one page), with two aliases folded:
 *   /t/{code}-{slug}/…  → /t/{code}/…   (the long title form serves the same page)
 *   /o/{id}-{any slug}… → /o/{id}-{the org's slug}…  when the controller passed the org's own
 *                                         URL as `canonicalUrl` (a wrong slug renders the page).
 * Tests\Feature\CanonicalTest.
 */
final class Canonical
{
    public static function url(?string $canonicalUrl = null): string
    {
        $path = '/' . ltrim(request()->getPathInfo(), '/');
        $path = preg_replace('#^/t/([0-9A-Za-z]+)-[^/]*#', '/t/$1', $path);
        if (is_string($canonicalUrl) && preg_match('~^https?://[^/]+(/o/(\d+)-[^/?#]*)~', $canonicalUrl, $c)
            && preg_match('#^/o/' . $c[2] . '-[^/]*#', $path))
            $path = preg_replace('#^/o/' . $c[2] . '-[^/]*#', $c[1], $path);
        return rtrim((string) config('app.url'), '/') . ($path === '/' ? '' : rtrim($path, '/'));
    }
}
