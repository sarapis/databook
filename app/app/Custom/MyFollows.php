<?php

namespace App\Custom;

/**
 * What the signed-in reader follows, read once per request (the title page's header button and
 * its Exams/Candidates prompts both ask; 2026-11-25: the button looked the same whether or not
 * you already followed the title). The api's /follows/mine is the one source; a failure or a
 * signed-out reader is "not following", so the page offers the form as before. Kept on the
 * request, never in a cache: a follow made a moment ago must show on the next page.
 */
class MyFollows
{
    private const KEY = 'db.myfollows';
    public const TIMEOUT = 3;

    /** @return array[] the reader's active follows ([] signed out or when the api cannot say) */
    public static function all(): array
    {
        if (DatabookAPI::userToken() === null)
            return [];
        $attrs = request()->attributes;
        if (!$attrs->has(self::KEY)) {
            [$status, $body] = DatabookAPI::adminReq('/follows/mine', 'get', null, self::TIMEOUT);
            $attrs->set(self::KEY, $status === 200 && is_array($body['follows'] ?? null) ? $body['follows'] : []);
        }
        return $attrs->get(self::KEY);
    }

    /**
     * Put an address's follows on its account (docs/FOLLOW-ACCOUNTS-PLAN.md), at a confirm, for the
     * person just made or found (follows made by email before an address had an account become the
     * person's at their first signed-in read of /follows/mine, in the api). The api never moves a
     * follow from one person to another. Best effort, never
     * throws: a follow is the reader's by address either way (/follows/mine matches both).
     * Returns how many follows took the person, or null when the api could not say.
     */
    public static function attach(int $personId, string $email): ?int
    {
        try {
            [$status, $body] = DatabookAPI::adminReq('/restricted/follows/attach', 'post',
                ['email' => $email, 'person_id' => $personId], self::TIMEOUT);
        } catch (\Throwable $e) {
            report(new \RuntimeException('follow: attaching follows to an account failed (' . get_class($e) . ')'));
            return null;
        }
        if ($status !== 200 || ($body['ok'] ?? false) !== true) {
            report(new \RuntimeException("follow: attaching follows to person $personId failed (HTTP $status)"));   // never the address
            return null;
        }
        return (int) ($body['attached'] ?? 0);
    }

    /** The reader's follow of one title, or null. */
    public static function title(string $code): ?array
    {
        return self::of('title', $code);
    }

    /** The reader's follow of one thing (kind + target as the api stores it), or null. */
    public static function of(string $kind, string $target): ?array
    {
        if ($target === '')
            return null;
        foreach (self::all() as $f)
            if (is_array($f) && ($f['kind'] ?? null) === $kind && (string) ($f['target'] ?? '') === $target)
                return $f;
        return null;
    }
}
