<?php

namespace App\Custom;

/**
 * The words a follower reads about their own follow, in one place (2026-11-25 walkthrough: the
 * confirmation email listed every change whatever was ticked, promised "a few emails a year" to a
 * weekly-digest reader, and the confirmed page said "weekly digest" to a Right-away follower).
 * The changes they chose come from the api in the follow panel's own words (modules/follows
 * OPTIONS, `chosen`); how they hear is said here, the same way in each email and page.
 */
class FollowWording
{
    /** How a follower hears, as a sentence: $delivery immediate|digest|none, $cadence weekly|daily. */
    public static function delivery(?string $delivery, ?string $cadence = 'weekly'): string
    {
        // One email a day at most (FOLLOWING-EXPANSION-PLAN §3b): "right away" is gone (an old one reads as email).
        if ($delivery === 'none')
            return 'Feed only: what changes is in your Feed when you sign in to Databook.';
        return match ($cadence) {
            'weekly' => 'In your weekly email, on Mondays. A week with nothing new sends no email.',
            'none' => 'In your Feed: your Databook email is off. Turn it on under Following.',
            default => 'In your daily email: one a day at most, and none on a day with nothing new.',
        };
    }

    /**
     * What a follower is told about their Databook account (docs/FOLLOW-ACCOUNTS-PLAN.md, owner
     * 2026-11-25: confirming a follow makes the account, or puts the follow on the one the address
     * has). $account new | existing | signed_in; anything else (identity off, or the account could
     * not be made) says nothing, so a reader is never told about an account that does not exist.
     * 'new' also says they are on Databook Updates (owner, 2026-11-25: followers join it), so nobody
     * is added to a list without being told.
     */
    public static function account(?string $account): ?string
    {
        return match ($account) {
            'new' => 'You now have a Databook account with this email address. Sign in any time to see and change '
                . 'everything you follow in one place; there is no password, we email you a link. You will also get '
                . 'Databook Updates, our occasional email about Databook, and each one has a link to stop it.',
            'existing' => 'This follow is on your Databook account. Sign in with this email address to see it '
                . 'with everything else you follow.',
            'signed_in' => 'It is listed under Following on your Databook account, with everything else you follow.',
            default => null,
        };
    }

    /** "2026-11-02" as "November 2, 2026"; anything unreadable as given. */
    public static function day(?string $iso): string
    {
        if (!is_string($iso) || !preg_match('/^\d{4}-\d{2}-\d{2}/', $iso))
            return (string) $iso;
        return DateText::date(substr($iso, 0, 10)) ?? $iso;
    }

    /** Whether any line of an update email is a certification (its footnote prints only then). */
    public static function hasCertification(array $follows): bool
    {
        foreach ($follows as $f)
            foreach ((array) ($f['events'] ?? []) as $e)
                if (($e['event'] ?? null) === 'certified')
                    return true;
        return false;
    }

    /** A path to come back to from the confirm link (?from=): a title, its Candidates tab, a
     *  contract, or the solicitations list. Anything else is dropped, never linked. */
    public static function backPath(?string $from): ?string
    {
        $from = (string) $from;
        return preg_match('~^/(t/[0-9A-Z]{5}(/candidates)?|procurement/contract/[A-Z0-9-]{5,40}|procurement/solicitations|procurement/vendor/[0-9]{1,12}|jobs)$~', $from)
            ? $from : null;
    }
}
