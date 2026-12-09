<?php

namespace App\Custom;

/**
 * GA4's `sign_up` key event, one per account Databook makes (2026-12-02: GA counted 1 sign_up
 * for 11-19 → 11-30 while 92 people were made). The server decides, at the point it knows a
 * `person` row was INSERTED (People::signIn / forFollowAddress report it), and queues the event
 * in the session; the next page that loads Google Analytics (sub/head) sends it and forgets it.
 *
 * Why not on the landing page: a new account lands on /my, and GA never loads there (the privacy
 * note; IdentityTest). Why not the Measurement Protocol: it needs an API secret on the property
 * and a client id the server does not have for a reader it never saw on a public page. So the event
 * waits in the session (30 days) for a public page; one that never comes is a lost count, never a
 * double one: a reload finds the session key gone, and a second confirm makes no person.
 *
 * `method` names the path, never the person: `account` (signed up at accounts.databook.nyc),
 * `invitation` (the same, from an invitation that was waiting for the address), `follow`
 * (confirmed a follow by email: docs/FOLLOW-ACCOUNTS-PLAN.md). An account made with no browser
 * (a reply by email, `follows:make-accounts`) sends nothing. Tests\Feature\AccountEventTest.
 */
final class AccountEvent
{
    public const SESSION_KEY = 'ga_sign_up';
    public const METHODS = ['account', 'invitation', 'follow'];

    public static function queue(string $method): void
    {
        if (in_array($method, self::METHODS, true))
            session()->put(self::SESSION_KEY, $method);
    }

    /** The queued method, once: the page that calls this sends it. */
    public static function pull(): ?string
    {
        if (!app()->bound('session') || !request()->hasSession())
            return null;
        $m = session()->pull(self::SESSION_KEY);
        return is_string($m) && in_array($m, self::METHODS, true) ? $m : null;
    }
}
