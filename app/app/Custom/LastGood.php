<?php

namespace App\Custom;

use Illuminate\Support\Facades\Cache;

/**
 * An api payload a page can always render: fresh when the api answers quickly,
 * otherwise the last good one.
 *
 * Why (2026-10-04): the home page is built on the server and sends nothing until
 * its api calls return. For ~2 minutes after an api restart the api is at full
 * CPU warming caches, every call waits out its timeout, and the browser shows a
 * white page (nginx logged the owner's request as 499, abandoned). With this, a
 * slow or down api costs one short wait per freshTtl, never a blank page.
 *
 * - A fresh hit is served with no api call.
 * - A miss calls $fetch; a payload $valid accepts is cached fresh AND kept as
 *   the last good one (for $keepFor seconds).
 * - A failed call serves the last good payload and re-caches it as fresh for
 *   $retryAfter seconds, so the next requests do not each wait on the api.
 * - With no last good payload, the failed value is returned (the page's own
 *   "unavailable" handling applies) and cached for $retryAfter seconds too, so
 *   while a dependency is down only one request a minute waits on it.
 * - fetchMany() does the same for several keys, fetching the misses together
 *   (in parallel, when $fetchAll does), so the waits do not add up.
 *
 * Payloads must be arrays or scalars: the cache refuses objects (L13 hardening,
 * test_l13_unserialization.py).
 */
class LastGood
{
    public static function fetch(string $key, int $freshTtl, callable $fetch, callable $valid,
                                 int $retryAfter = 60, int $keepFor = 30 * 86400)
    {
        $fresh = Cache::get("lastgood:fresh:$key");
        if ($fresh !== null)
            return $fresh;
        return self::settle($key, $fetch(), $freshTtl, $valid, $retryAfter, $keepFor);
    }

    /**
     * Several payloads at once. $items maps cache key => what to fetch (e.g. a
     * uri); $fetchAll receives the items that are NOT fresh and returns their
     * values under the same keys. Returns every key's value.
     */
    public static function fetchMany(array $items, int $freshTtl, callable $fetchAll, callable $valid,
                                     int $retryAfter = 60, int $keepFor = 30 * 86400): array
    {
        $out = $misses = [];
        foreach ($items as $key => $what) {
            $fresh = Cache::get("lastgood:fresh:$key");
            if ($fresh !== null)
                $out[$key] = $fresh;
            else
                $misses[$key] = $what;
        }
        $got = $misses ? $fetchAll($misses) : [];
        foreach ($misses as $key => $_)
            $out[$key] = self::settle($key, $got[$key] ?? false, $freshTtl, $valid, $retryAfter, $keepFor);
        return $out;
    }

    private static function settle(string $key, $value, int $freshTtl, callable $valid,
                                   int $retryAfter, int $keepFor)
    {
        if ($valid($value)) {
            Cache::put("lastgood:fresh:$key", $value, $freshTtl);
            Cache::put("lastgood:keep:$key", $value, $keepFor);
            return $value;
        }
        $kept = Cache::get("lastgood:keep:$key");
        $serve = $kept !== null ? $kept : $value;
        if ($serve !== null)
            Cache::put("lastgood:fresh:$key", $serve, $retryAfter);
        return $serve;
    }
}
