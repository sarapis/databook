<?php

namespace App\Custom;

/**
 * The signed "stop all of these emails" link in a contribution-notice email
 * (docs/CONTRIBUTION-LOOP-PLAN.md §5.5). The link is the authority, so no sign-in is
 * needed, like SiteReminders' per-project link; it names a person, never an address.
 */
class NoticeLinks
{
    public static function signature(int $personId): string
    {
        return hash_hmac('sha256', 'contribution-notices|' . $personId, (string) config('app.key'));
    }

    public static function valid(int $personId, string $sig): bool
    {
        return $personId > 0 && $sig !== '' && hash_equals(self::signature($personId), $sig);
    }

    public static function stopUrl(int $personId): string
    {
        return route('notifications.stop', ['person' => $personId, 'sig' => self::signature($personId)]);
    }
}
