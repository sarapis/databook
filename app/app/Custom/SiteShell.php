<?php

namespace App\Custom;

use Illuminate\Http\Request;

/**
 * Who sees the one site shell (<x-db.site-shell>; docs/SITE-SHELL-AND-CHAT-PLAN.md §5).
 *
 * A TRIAL for signed-in people: `site.shell` (SITE_SHELL) says who is in it, and each
 * person can step back to the classic layout (a cookie, set from the account menu)
 * without signing out. Signed-out readers always get today's design. layout.blade.php
 * branches on on(); a page drawn in the shell is never shared by a cache
 * (Http\Middleware\SiteShellPrivate).
 */
class SiteShell
{
    public const COOKIE = 'db_layout';
    public const CLASSIC = 'classic';
    public const ROLLOUTS = ['off', 'admin', 'signed_in'];
    // The TOP MENU (owner, 2026-11-09 prototype; THE menu since 2026-11-13: "we should deprecate
    // the left side menu"): the top level (City Government, Projects, Maps, About) in the app bar,
    // each dropping its pages down. The left rail no longer shows at laptop width; its markup is
    // the PHONE drawer. The cookie that opted in is only cleared now (SiteLayout).
    public const NAV_COOKIE = 'db_nav';
    public const TOP = 'top';

    public static function rollout(): string
    {
        $r = (string) config('site.shell', 'off');
        return in_array($r, self::ROLLOUTS, true) ? $r : 'off';
    }

    /** May this person use the shell (whatever they chose)? */
    public static function eligible(?array $me): bool
    {
        if (!config('identity.enabled') || !$me)
            return false;
        return match (self::rollout()) {
            'signed_in' => true,
            'admin' => in_array('admin', (array) ($me['roles'] ?? []), true),
            default => false,
        };
    }

    /** Does this request draw the shell? Eligible, and not stepped back to classic. */
    public static function on(?array $me, ?Request $request = null): bool
    {
        $request ??= request();
        return self::eligible($me) && $request->cookie(self::COOKIE) !== self::CLASSIC;
    }

    /**
     * Does this page draw the top menu? Every shell page does (the left rail is retired at laptop
     * width, owner 2026-11-13), and so does every Workspace page with a signed-in person, whatever
     * the shell's rollout: the Workspace always drew the menu, so it is where most people saw the
     * rail. Identity off (the legacy basic-auth Workspace) keeps the rail: there is no person.
     */
    public static function topMenu(?array $me, ?Request $request = null, bool $workspace = false): bool
    {
        return $workspace ? $me !== null && (bool) config('identity.enabled') : self::on($me, $request);
    }
}
