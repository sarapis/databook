<?php

namespace App\Custom;

use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\Log;
use Illuminate\Support\Sleep;
use Throwable;

/**
 * "Sent" told to the api right after each email, for the mail commands (notices:send,
 * recommendations:send; review 2026-11-20 M8: send first, record after).
 *
 * - record(): the api's "these were sent" call, tried TRIES times.
 * - When it still fails, keep() parks the call in the cache and the command stops; the NEXT run
 *   replays it with replay() BEFORE asking who is due, and sends nothing while it cannot. So a
 *   failed record re-sends nobody every few minutes; it waits for the api.
 *
 * ⚠ The cache is the app container's (CACHE_DRIVER file): a deploy that recreates the container
 *   between a failed record and the next run loses what was parked, and those emails can go out
 *   once more. Rare (both at once) and bounded at one repeat.
 */
class SendRecord
{
    public const TRIES = 3;
    public const WAIT_MS = 500;

    /** POST $body to the api's $uri until it answers 200, TRIES times. */
    public static function record(string $uri, array $body): bool
    {
        for ($i = 1; $i <= self::TRIES; $i++) {
            [$st] = DatabookAPI::adminReq($uri, 'post', $body, 30);
            if ($st === 200)
                return true;
            if ($i < self::TRIES)
                Sleep::for(self::WAIT_MS * $i)->milliseconds();
        }
        return false;
    }

    /** Park a record the api did not take, for the next run of $key's command. */
    public static function keep(string $key, string $uri, array $body): void
    {
        try {
            $parked = (array) Cache::get(self::cacheKey($key), []);
            $parked[] = ['uri' => $uri, 'body' => $body];
            Cache::forever(self::cacheKey($key), $parked);
        } catch (Throwable $e) {
            report($e);
        }
    }

    /**
     * Replay what an earlier run of $key's command could not record. True when nothing is left:
     * the run may go on. False when the api still refuses one: send nothing this run.
     */
    public static function replay(string $key): bool
    {
        $parked = array_values((array) Cache::get(self::cacheKey($key), []));
        while ($parked) {
            $next = $parked[0];
            if (!self::record((string) $next['uri'], (array) $next['body'])) {
                Cache::forever(self::cacheKey($key), $parked);
                Log::error('[' . $key . '] an earlier run\'s sends are still not recorded; nothing is sent until they are');
                return false;
            }
            array_shift($parked);
        }
        Cache::forget(self::cacheKey($key));
        return true;
    }

    private static function cacheKey(string $key): string
    {
        return 'send-record:unrecorded:' . $key;
    }
}
