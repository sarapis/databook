<?php

namespace App\Custom;

/**
 * The Renewal Review Queue's address, for a link on a PUBLIC page.
 *
 * Owner, 2026-10-07: the queue moved into the Workspace (/review/renewals, any
 * signed-in person) and off the public site. Public pages still show the figures
 * that led to it (contracts ending each year, each flag's count), but link them to
 * the queue only for someone signed in; for everyone else href() is null and the
 * figure renders as plain text. One owner, so no page decides this for itself
 * (test_renewal_queue_in_workspace.py).
 */
class RenewalQueue
{
    public static function available(): bool
    {
        return config('identity.enabled') && (bool) request()->attributes->get('me');
    }

    /** One contract's review page, or null for a visitor who is not signed in
     *  (docs/RENEWAL-REVIEW-RESEARCH-PLAN.md PR 5: the public contract page's link). */
    public static function contractHref(string $contractId): ?string
    {
        if (!self::available() || !preg_match('/^[A-Za-z0-9]{2,8}-[A-Za-z0-9-]{3,40}$/', $contractId))
            return null;
        return route('review.renewals.contract', ['contract' => $contractId]);
    }

    /** The queue's URL with these filters, or null for a visitor who is not signed in. */
    public static function href(array $params = [], string $fragment = ''): ?string
    {
        if (!self::available())
            return null;
        return route('review.renewals', $params) . ($fragment !== '' ? '#' . $fragment : '');
    }
}
