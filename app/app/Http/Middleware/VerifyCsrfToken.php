<?php

namespace App\Http\Middleware;

use Illuminate\Foundation\Http\Middleware\PreventRequestForgery as Middleware;

/*
 * Laravel 13 renamed the framework class to PreventRequestForgery and kept
 * VerifyCsrfToken as a DEPRECATED alias. Measured through the real web stack,
 * the two behave identically here on all seven cases probed, including the
 * new origin check: a tokenless POST carrying `Sec-Fetch-Site: same-origin`
 * is ACCEPTED (Laravel 8 answered 419), and a tokenless cross-site POST is
 * still refused. Browsers set that header and scripts cannot, so it is not a
 * way round CSRF. The class name here stays VerifyCsrfToken because
 * app/Http/Kernel.php and any exclusion refer to it.
 */

class VerifyCsrfToken extends Middleware
{
    /**
     * The URIs that should be excluded from CSRF verification.
     *
     * @var array
     */
    protected $except = [
        // Called by the IdP's worker, never a browser, so it carries no session
        // or token: the SIGNED logout token is its authentication, verified in
        // OidcClient::verifyLogoutToken.
        'auth/backchannel-logout',
        // A mail client's one-click unsubscribe (RFC 8058) carries no session: the signed
        // link is its authority (App\Custom\SiteReminders, decision 48).
        'sites/*/reminders/stop',
        'about/reminders/stop',      // Ops' address for it on 10-29/30 (routes/web.php)
        // The same for a followed title's update emails (routers/title_follow.py: the HMAC is it).
        'follow/stop/*',
        'follow/off/*',
        'follow/stop-all/*',
        'notifications/stop/*',      // the contribution-notice email's one-click unsubscribe (RFC 8058)
        // An update email's one-click stop (App\Identity\Subscriptions: the HMAC is it), and
        // Resend's signed webhook (App\Custom\ResendContacts::verifyWebhook).
        'updates/stop/*',
        'hooks/resend',
        // A suggestion email's one-click "no more suggestions" (RFC 8058; App\Http\Controllers\RecommendLink):
        // the email's own key is its authority.
        'r/*/stop',
    ];
}
