<?php

namespace App\Custom;

/**
 * The answer when the api could not be read: 503, never stored by a cache, retried.
 * A failed call is never served as "no data" or "not found" (review 2026-11-14 M4):
 * readers, crawlers and caches take those as the truth.
 */
class Unavailable
{
    /** The "briefly unavailable" page (errors/service-unavailable reloads itself). */
    public static function page(int $retryAfter = 5)
    {
        return response()->view('errors.service-unavailable', [], 503,
            ['Retry-After' => (string) $retryAfter, 'Cache-Control' => 'no-store']);
    }

    /** For a feed (RSS, iCal): no body a reader could parse as an empty feed. */
    public static function feed(int $retryAfter = 300)
    {
        return response('The feed is briefly unavailable.', 503,
            ['Content-Type' => 'text/plain; charset=utf-8', 'Retry-After' => (string) $retryAfter, 'Cache-Control' => 'no-store']);
    }

    /** Stop the request with the page. */
    public static function abort(int $retryAfter = 5): never
    {
        abort(self::page($retryAfter));
    }
}
